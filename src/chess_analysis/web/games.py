"""Routes of the games: the list, one game and its analysis, the synchronisation, the
import of a finished game, and the moves of the game in progress."""

import asyncio
from collections.abc import AsyncIterator
from typing import Annotated, Any

import chess
from fastapi import APIRouter, Body, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from chess_analysis.chess_com import (
    ChessComError,
    ChessComGameNotFound,
    ChessComOffline,
    ChessComRateLimited,
    Month,
)
from chess_analysis.config import Opening
from chess_analysis.game_analysis.analysis_queue import AnalysisQueue
from chess_analysis.game_analysis.departure import Departure
from chess_analysis.game_analysis.review import GameMove, review_game
from chess_analysis.game_collection.analyses import PositionEvaluation
from chess_analysis.game_collection.events import GameFeed, Subscription
from chess_analysis.game_collection.games import (
    NO_OPENING,
    Color,
    GameFilter,
    ListedGame,
    TimeClass,
    UserResult,
)
from chess_analysis.game_collection.game_in_progress import GameInProgress
from chess_analysis.game_collection.game_page_import import (
    GAME_NUMBER,
    GamePageImport,
    GameRefused,
)
from chess_analysis.game_collection.storage import GameStore
from chess_analysis.game_collection.synchronization import (
    MonthImport,
    Synchronization,
    SyncStatus,
)
from chess_analysis.notation import NamedMove, named_move
from chess_analysis.repertoire.storage import DataFileError, RepertoireStore
from chess_analysis.web.analysis import Evaluation
from chess_analysis.web.server_sent_events import EventStream

# How often a stream of events looks for news.
_POLL_SECONDS = 0.2
_PREPARATION_OFF = "Przygotowanie analizy partii w toku jest wyłączone w konfiguracji."
# Says nothing of what was sent (game preparation specification 2.1).
_NOT_A_REPORT = "To nie jest numer partii i lista jej legalnych ruchów."


class GameList(BaseModel):
    # Newest first.
    games: list[ListedGame]
    sync: SyncStatus


class GamePosition(BaseModel):
    # Both null where the game ends by mate or stalemate.
    score: Evaluation | None
    # The engine's best move.
    best: NamedMove | None


class GameView(ListedGame):
    """A game with its moves, what the analysis found and where it leaves the repertoire."""

    pgn: str
    variant_key: str | None
    # From the initial position.
    moves: list[GameMove]
    # One more than the moves, from the initial position; empty unless the analysis is ready.
    positions: list[GamePosition]
    # Of the analysis; null unless it is ready.
    depth: int | None
    # Some move was judged without knowing whether it is a book move.
    book_unknown: bool
    # Why the analysis failed, written for the user.
    problem: str | None
    # Follows the repertoire as it is now. Null for a game of no opening, of an
    # opening that is not built, and for one too short to be analysed.
    departure: Departure | None


class MonthRequest(BaseModel):
    year: Annotated[StrictInt, Field(ge=1, le=9999)]
    month: Annotated[StrictInt, Field(ge=1, le=12)]


class ImportRequest(BaseModel):
    # The address of the page of a finished game on chess.com.
    url: str


class GameInProgressReport(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    number: Annotated[str, Field(pattern=f"^{GAME_NUMBER}$")]
    # In SAN, all of them from the initial position.
    moves: list[str]


class ImportedGame(BaseModel):
    uuid: str
    # False when the collection had the game.
    added: bool


def games_router(
    openings: list[Opening],
    store: GameStore,
    synchronization: Synchronization,
    feed: GameFeed,
    analyses: AnalysisQueue,
    repertoires: RepertoireStore,
    page_import: GamePageImport,
    game_in_progress: GameInProgress | None,
) -> APIRouter:
    """`game_in_progress` is None where the configuration turns its route off."""
    router = APIRouter(prefix="/api/games")
    configured = {opening.id: opening for opening in openings}
    opening_filters = configured.keys() | {NO_OPENING}

    @router.get("")
    def list_games(
        time_class: TimeClass | None = None,
        color: Color | None = None,
        result: UserResult | None = None,
        opening_id: str | None = None,
    ) -> GameList:
        if opening_id is not None and opening_id not in opening_filters:
            raise HTTPException(422, detail=f"Nieznany debiut {opening_id!r}.")
        wanted = GameFilter(
            time_class=time_class, color=color, result=result, opening_id=opening_id
        )
        return GameList(
            games=[analyses.listed(game) for game in store.games() if wanted.allows(game)],
            sync=synchronization.status(),
        )

    @router.get("/events")
    async def follow_games() -> EventStream:
        """Server-sent events: `sync_status` at once, then what happens to the collection."""
        subscription = feed.subscribe()
        return EventStream(
            _events(subscription, synchronization.status()), on_close=subscription.close
        )

    @router.post("/sync", status_code=202)
    def check_now() -> SyncStatus:
        synchronization.request_check()
        return synchronization.status()

    @router.post("/months")
    def fetch_month(request: MonthRequest) -> MonthImport:
        try:
            return synchronization.fetch_month(Month(request.year, request.month))
        except ChessComRateLimited as error:
            raise HTTPException(429, detail=str(error)) from error
        except ChessComError as error:
            raise HTTPException(502, detail=str(error)) from error
        except DataFileError as error:
            raise HTTPException(500, detail=str(error)) from error

    @router.post("/import", status_code=201)
    def import_game(request: ImportRequest, response: Response) -> ImportedGame:
        try:
            imported = page_import.import_game(request.url)
        except GameRefused as error:
            raise HTTPException(error.status, detail=str(error)) from error
        except ChessComGameNotFound as error:
            # The answer that a game gets while it is on, so it is the same refusal.
            raise HTTPException(409, detail=str(error)) from error
        except ChessComRateLimited as error:
            raise HTTPException(429, detail=str(error)) from error
        except ChessComOffline as error:
            raise HTTPException(503, detail=str(error)) from error
        except ChessComError as error:
            raise HTTPException(502, detail=str(error)) from error
        except DataFileError as error:
            raise HTTPException(500, detail=str(error)) from error
        if not imported.added:
            response.status_code = 200
        return ImportedGame(uuid=imported.uuid, added=imported.added)

    @router.post("/in-progress", status_code=204)
    def report_game_in_progress(body: Annotated[Any, Body()] = None) -> None:
        if game_in_progress is None:
            raise HTTPException(404, detail=_PREPARATION_OFF)
        # Validated here: the framework's answer to an invalid body repeats its values.
        try:
            report = GameInProgressReport.model_validate(body)
            game_in_progress.report(int(report.number), report.moves)
        except ValueError:
            raise HTTPException(422, detail=_NOT_A_REPORT) from None

    @router.get("/{uuid}")
    def show_game(uuid: str) -> GameView:
        game = store.game(uuid)
        if game is None:
            raise _unknown_game()
        try:
            reviewed = review_game(game, analyses.listed(game), configured, repertoires)
        except DataFileError as error:
            raise HTTPException(500, detail=str(error)) from error
        analysis, found = game.analysis, reviewed.analysis
        moves = [chess.Move.from_uci(move.uci) for move in reviewed.moves]
        return GameView(
            **dict(reviewed.entry),
            pgn=game.pgn,
            variant_key=game.variant_key,
            moves=reviewed.moves,
            positions=[] if found is None else _describe_positions(moves, found.positions),
            depth=None if found is None else found.depth,
            book_unknown=found is not None and found.book_unknown,
            problem=analyses.problem(uuid) if analysis is None else analysis.problem,
            departure=reviewed.departure,
        )

    @router.post("/{uuid}/analysis", status_code=202)
    def analyse_again(uuid: str) -> ListedGame:
        try:
            entry = analyses.reanalyse(uuid)
        except DataFileError as error:
            raise HTTPException(500, detail=str(error)) from error
        if entry is None:
            raise _unknown_game()
        return entry

    return router


def _unknown_game() -> HTTPException:
    return HTTPException(404, detail="Nie ma takiej partii w zbiorze.")


def _describe_positions(
    moves: list[chess.Move], evaluations: tuple[PositionEvaluation, ...]
) -> list[GamePosition]:
    board = chess.Board()
    described = []
    for move, evaluation in zip([*moves, None], evaluations, strict=True):
        if evaluation.best is None:
            described.append(GamePosition(score=None, best=None))
        else:
            described.append(
                GamePosition(
                    score=Evaluation(cp=evaluation.cp, mate=evaluation.mate),
                    best=named_move(board, chess.Move.from_uci(evaluation.best)),
                )
            )
        if move is not None:
            board.push(move)
    return described


async def _events(
    subscription: Subscription, status: SyncStatus
) -> AsyncIterator[tuple[str, dict]]:
    yield "sync_status", status.model_dump(mode="json")
    while True:
        for event in subscription.take():
            yield event
        await asyncio.sleep(_POLL_SECONDS)

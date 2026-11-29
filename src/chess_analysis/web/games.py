"""Routes of the games: the list, one game and its analysis, and the synchronisation."""

import asyncio
from collections.abc import AsyncIterator
from typing import Annotated

import chess
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StrictInt

from chess_analysis.chess_com import ChessComError, ChessComRateLimited, Month
from chess_analysis.config import Opening
from chess_analysis.game_analysis.analysis_queue import AnalysisQueue
from chess_analysis.game_analysis.departure import Departure, find_departure
from chess_analysis.game_analysis.game_moves import GameRecord, read_game
from chess_analysis.game_collection.analyses import GameAnalysis, PositionEvaluation
from chess_analysis.game_collection.events import GameFeed, Subscription
from chess_analysis.game_collection.games import (
    NO_OPENING,
    Color,
    GameFilter,
    ListedGame,
    TimeClass,
    UserResult,
)
from chess_analysis.game_collection.storage import GameStore
from chess_analysis.game_collection.synchronization import (
    MonthImport,
    Synchronization,
    SyncStatus,
)
from chess_analysis.move_classification import Category
from chess_analysis.notation import NamedMove, line_moves, named_move
from chess_analysis.repertoire.storage import DataFileError, RepertoireStore
from chess_analysis.web.analysis import Evaluation
from chess_analysis.web.server_sent_events import EventStream

# How often a stream of events looks for news.
_POLL_SECONDS = 0.2


class GameList(BaseModel):
    # Newest first.
    games: list[ListedGame]
    sync: SyncStatus


class GameMove(BaseModel):
    uci: str
    san: str
    # The position after the move.
    fen: str
    # The seconds on the mover's clock after the move; null when the game has none.
    clock: float | None
    # Both null unless the analysis is ready.
    category: Category | None
    loss: float | None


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


def games_router(
    openings: list[Opening],
    store: GameStore,
    synchronization: Synchronization,
    feed: GameFeed,
    analyses: AnalysisQueue,
    repertoires: RepertoireStore,
) -> APIRouter:
    router = APIRouter(prefix="/api/games")
    configured = {opening.id: opening for opening in openings}
    opening_filters = configured.keys() | {NO_OPENING}

    def departure_of(
        opening_id: str | None, moves: list[chess.Move], best_moves: list[str | None]
    ) -> Departure | None:
        """Raises `DataFileError`."""
        opening = configured.get(opening_id)
        if opening is None:
            return None
        choices = repertoires.choices(opening.id)
        return find_departure(
            opening,
            repertoires.load(opening),
            {position: choice.move for position, choice in choices.items()},
            moves,
            best_moves,
        )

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

    @router.get("/{uuid}")
    def show_game(uuid: str) -> GameView:
        game = store.game(uuid)
        if game is None:
            raise _unknown_game()
        entry = analyses.listed(game)
        record = read_game(game.pgn)
        moves = [played.move for played in record.moves]
        analysis = game.analysis
        # The analysis whose result can be shown.
        found = analysis if analysis is not None and analysis.state == "ready" else None
        departure = None
        if entry.analysis_state != "skipped":
            if found is None:
                best_moves = [None] * (len(moves) + 1)
            else:
                best_moves = [position.best for position in found.positions]
            try:
                departure = departure_of(game.opening_id, moves, best_moves)
            except DataFileError as error:
                raise HTTPException(500, detail=str(error)) from error
        return GameView(
            **dict(entry),
            pgn=game.pgn,
            variant_key=game.variant_key,
            moves=_describe_moves(record, found),
            positions=[] if found is None else _describe_positions(moves, found.positions),
            depth=None if found is None else found.depth,
            book_unknown=found is not None and found.book_unknown,
            problem=analyses.problem(uuid) if analysis is None else analysis.problem,
            departure=departure,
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


def _describe_moves(record: GameRecord, analysis: GameAnalysis | None) -> list[GameMove]:
    """The moves of a game, judged when there is a ready `analysis`."""
    named = line_moves(chess.Board(), [played.move for played in record.moves])
    judged = [None] * len(named) if analysis is None else analysis.moves
    return [
        GameMove(
            uci=move.uci,
            san=move.san,
            fen=move.fen,
            clock=played.clock,
            category=None if found is None else found.category,
            loss=None if found is None else found.loss,
        )
        for move, played, found in zip(named, record.moves, judged, strict=True)
    ]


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

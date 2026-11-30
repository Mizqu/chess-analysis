"""Routes of the engine analysis of the position on display."""

import asyncio
import contextlib
from collections.abc import AsyncIterator
from typing import Literal

import chess
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from chess_analysis.config import AnalysisLineCount, EngineConfig
from chess_analysis.engine import Line
from chess_analysis.live_analysis import DepthAnalysis, LiveAnalysis, LiveSearch
from chess_analysis.live_classification import JudgedMove, LiveClassification
from chess_analysis.move_classification import Category, Classification
from chess_analysis.move_quality import expected_score
from chess_analysis.notation import NamedMove, played_moves, read_uci_move
from chess_analysis.settings import UNLIMITED_DEPTH, ChosenDepth
from chess_analysis.web.notation import parse_position
from chess_analysis.web.server_sent_events import EventStream

# A stream sends at most five results a second.
_UPDATE_INTERVAL_SECONDS = 0.2


class AnalysisDefaults(BaseModel):
    """The depth and the number of lines to offer before the user chooses."""

    depth: int
    lines: int


class Evaluation(BaseModel):
    """From White's point of view; exactly one field is set.

    `mate` counts the moves to mate and is negative when Black mates.
    """

    cp: int | None
    mate: int | None


class AnalysisLine(BaseModel):
    score: Evaluation
    moves: list[NamedMove]


class PositionAnalysis(BaseModel):
    """The data of an `analysis` event."""

    fen: str
    # Reached by every line.
    depth: int
    # Of the position: that of the first line.
    score: Evaluation
    # The expected result of White (0 to 1) that follows from the score.
    white_expected_score: float
    lines: list[AnalysisLine]


class MoveCategory(BaseModel):
    """The data of a `classification` event, about the move that led to the position."""

    # The number of that move in the `moves` of the request, from 1.
    ply: int
    category: Category
    # What the move gives up in expected result (0 to 1).
    loss: float
    # Whether the move was judged without knowing if it is a book move.
    book_unknown: bool


class AnalysisEnd(BaseModel):
    """The data of a `done` event: no further result of the position follows."""

    fen: str
    # The requested depth was reached, no move is legal, or a later request came.
    reason: Literal["completed", "game_over", "superseded"]
    # The result of the game as in PGN when no move is legal, otherwise null.
    result: str | None


def analysis_router(
    live: LiveAnalysis, classification: LiveClassification, settings: EngineConfig
) -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/analysis/defaults")
    def show_defaults() -> AnalysisDefaults:
        return AnalysisDefaults(depth=settings.analysis_depth, lines=settings.analysis_lines)

    # Asynchronous, so that requests take each other's place in the order they come.
    @router.get("/live")
    async def follow_analysis(
        lines: AnalysisLineCount, depth: ChosenDepth, moves: str = "", fen: str | None = None
    ) -> EventStream:
        """Server-sent events `analysis` as it deepens, then `done` or `error`.

        `moves`, in UCI and separated by commas, lead to the position to analyse
        from the initial position, or from `fen` for a board whose earlier moves
        are not known. A depth of 0 analyses without a limit. The analysis ends
        when the reader leaves and when another one is asked for.

        An event `classification` judges the last of the `moves`, as soon as it can
        and again when the deeper analysis judges it otherwise; `done` follows them.
        """
        start = chess.Board() if fen is None else parse_position(fen)
        board = _played(start, moves)
        loop = asyncio.get_running_loop()
        changed = asyncio.Event()

        def notify() -> None:
            # The loop may have ended while the application stops.
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(changed.set)

        judged = classification.follow(board, notify)
        search = live.start(
            board,
            lines=lines,
            depth=None if depth == UNLIMITED_DEPTH else depth,
            notify=notify,
            comparison_depth=classification.comparison_depth,
        )
        # There may be something to send before the first change.
        changed.set()
        return EventStream(_events(search, judged, changed), on_close=search.abandon)

    return router


def _played(board: chess.Board, moves: str) -> chess.Board:
    """`board` after `moves`; an illegal move is answered with 422."""
    for ply, uci in enumerate(moves.split(",") if moves else [], start=1):
        try:
            board.push(read_uci_move(board, uci))
        except ValueError:
            raise HTTPException(
                422, detail=f"Nielegalny ruch {uci!r} (półruch {ply})."
            ) from None
    return board


async def _events(
    search: LiveSearch, judged: JudgedMove | None, changed: asyncio.Event
) -> AsyncIterator[tuple[str, dict]]:
    loop = asyncio.get_running_loop()
    fen = search.board.fen()
    sent = None
    classified = None
    next_result_at = loop.time()
    while True:
        await changed.wait()
        await _wait_for_the_turn(search, changed, next_result_at)
        # Cleared before the state is read, so that no later change is missed.
        changed.clear()
        state = search.state()
        awaits_book = False
        # Nothing of a position that is no longer wanted follows a later request.
        if not state.overtaken:
            if state.analysis not in (None, sent):
                sent = state.analysis
                next_result_at = loop.time() + _UPDATE_INTERVAL_SECONDS
                yield "analysis", _describe(search.board, sent).model_dump()
            if judged is not None:
                verdict = judged.verdict(state)
                awaits_book = verdict.awaits_book
                if verdict.classification not in (None, classified):
                    classified = verdict.classification
                    next_result_at = loop.time() + _UPDATE_INTERVAL_SECONDS
                    category = _categorise(judged.ply, classified)
                    yield "classification", category.model_dump(mode="json")
        if state.ending == "failed":
            yield "error", {"message": state.error}
            return
        if state.ending == "abandoned":
            return
        # A search that is over still waits for the book's answer that the category of
        # its move lacks, until a later request comes.
        if state.ending is not None and not awaits_book:
            end = AnalysisEnd(fen=fen, reason=state.ending, result=state.result)
            yield "done", end.model_dump()
            return


async def _wait_for_the_turn(search: LiveSearch, changed: asyncio.Event, turn: float) -> None:
    """Wait until the time `turn`, but not once a later request has taken the place."""
    loop = asyncio.get_running_loop()
    # In a loop: it can wake a sleeper slightly early.
    while (pause := turn - loop.time()) > 0:
        changed.clear()
        if search.state().overtaken:
            return
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(changed.wait(), pause)


def _categorise(ply: int, classification: Classification) -> MoveCategory:
    return MoveCategory(
        ply=ply,
        category=classification.category,
        loss=classification.loss,
        book_unknown=classification.book_unknown,
    )


def _describe(board: chess.Board, analysis: DepthAnalysis) -> PositionAnalysis:
    lines = [_describe_line(board, line) for line in analysis.lines]
    return PositionAnalysis(
        fen=board.fen(),
        depth=analysis.depth,
        score=lines[0].score,
        white_expected_score=expected_score(analysis.lines[0].score, chess.WHITE),
        lines=lines,
    )


def _describe_line(board: chess.Board, line: Line) -> AnalysisLine:
    score = line.score.white()
    return AnalysisLine(
        score=Evaluation(cp=score.score(), mate=score.mate()),
        moves=played_moves(board, line.moves),
    )

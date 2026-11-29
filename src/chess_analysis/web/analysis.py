"""Routes of the engine analysis of the position on display."""

import asyncio
import contextlib
from collections.abc import AsyncIterator
from typing import Annotated, Literal

import chess
from fastapi import APIRouter, HTTPException
from pydantic import AfterValidator, BaseModel, TypeAdapter

from chess_analysis.config import AnalysisDepth, AnalysisLineCount, EngineConfig
from chess_analysis.engine import Line
from chess_analysis.live_analysis import DepthAnalysis, LiveAnalysis, LiveSearch
from chess_analysis.notation import NamedMove, played_moves, read_uci_move
from chess_analysis.web.server_sent_events import EventStream

# A stream sends at most five results a second.
_UPDATE_INTERVAL_SECONDS = 0.2
# The depth that asks for an analysis without a limit.
_UNLIMITED_DEPTH = 0


def _unlimited_or_allowed(depth: int) -> int:
    if depth != _UNLIMITED_DEPTH:
        TypeAdapter(AnalysisDepth).validate_python(depth)
    return depth


RequestedDepth = Annotated[int, AfterValidator(_unlimited_or_allowed)]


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
    lines: list[AnalysisLine]


class AnalysisEnd(BaseModel):
    """The data of a `done` event: no further result of the position follows."""

    fen: str
    # The requested depth was reached, no move is legal, or a later request came.
    reason: Literal["completed", "game_over", "superseded"]
    # The result of the game as in PGN when no move is legal, otherwise null.
    result: str | None


def analysis_router(live: LiveAnalysis, settings: EngineConfig) -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/analysis/defaults")
    def show_defaults() -> AnalysisDefaults:
        return AnalysisDefaults(depth=settings.analysis_depth, lines=settings.analysis_lines)

    # Asynchronous, so that requests take each other's place in the order they come.
    @router.get("/live")
    async def follow_analysis(
        lines: AnalysisLineCount, depth: RequestedDepth, moves: str = ""
    ) -> EventStream:
        """Server-sent events `analysis` as it deepens, then `done` or `error`.

        `moves`, in UCI and separated by commas, lead from the initial position to
        the one to analyse. A depth of 0 analyses without a limit. The analysis
        ends when the reader leaves and when another one is asked for.
        """
        board = _played(moves)
        loop = asyncio.get_running_loop()
        changed = asyncio.Event()

        def notify() -> None:
            # The loop may have ended while the application stops.
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(changed.set)

        search = live.start(
            board,
            lines=lines,
            depth=None if depth == _UNLIMITED_DEPTH else depth,
            notify=notify,
        )
        # There may be something to send before the first change.
        changed.set()
        return EventStream(_events(search, changed), on_close=search.abandon)

    return router


def _played(moves: str) -> chess.Board:
    """The board after `moves`; an illegal move is answered with 422."""
    board = chess.Board()
    for ply, uci in enumerate(moves.split(",") if moves else [], start=1):
        try:
            board.push(read_uci_move(board, uci))
        except ValueError:
            raise HTTPException(
                422, detail=f"Nielegalny ruch {uci!r} (półruch {ply})."
            ) from None
    return board


async def _events(
    search: LiveSearch, changed: asyncio.Event
) -> AsyncIterator[tuple[str, dict]]:
    loop = asyncio.get_running_loop()
    fen = search.board.fen()
    sent = None
    next_result_at = loop.time()
    while True:
        await changed.wait()
        await _wait_for_the_turn(search, changed, next_result_at)
        # Cleared before the state is read, so that no later change is missed.
        changed.clear()
        state = search.state()
        # Nothing of a position that is no longer wanted follows a later request.
        if state.ending != "superseded" and state.analysis not in (None, sent):
            sent = state.analysis
            next_result_at = loop.time() + _UPDATE_INTERVAL_SECONDS
            yield "analysis", _describe(search.board, sent).model_dump()
        if state.ending == "failed":
            yield "error", {"message": state.error}
            return
        if state.ending == "abandoned":
            return
        if state.ending is not None:
            end = AnalysisEnd(fen=fen, reason=state.ending, result=state.result)
            yield "done", end.model_dump()
            return


async def _wait_for_the_turn(search: LiveSearch, changed: asyncio.Event, turn: float) -> None:
    """Wait until the time `turn`, but not once a later request has taken the place."""
    loop = asyncio.get_running_loop()
    # In a loop: it can wake a sleeper slightly early.
    while (pause := turn - loop.time()) > 0:
        changed.clear()
        if search.state().ending == "superseded":
            return
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(changed.wait(), pause)


def _describe(board: chess.Board, analysis: DepthAnalysis) -> PositionAnalysis:
    lines = [_describe_line(board, line) for line in analysis.lines]
    return PositionAnalysis(
        fen=board.fen(), depth=analysis.depth, score=lines[0].score, lines=lines
    )


def _describe_line(board: chess.Board, line: Line) -> AnalysisLine:
    score = line.score.white()
    return AnalysisLine(
        score=Evaluation(cp=score.score(), mate=score.mate()),
        moves=played_moves(board, line.moves),
    )

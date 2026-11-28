"""Routes that analyse a position with the engine."""

import asyncio

import chess
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from chess_analysis.config import AnalysisDepth, AnalysisLineCount, EngineConfig
from chess_analysis.engine import Abandonment, AnalysisAbandoned, Engine, EngineError, Line
from chess_analysis.notation import NamedMove, played_moves
from chess_analysis.web.notation import parse_position


class AnalysisRequest(BaseModel):
    fen: str
    depth: AnalysisDepth
    lines: AnalysisLineCount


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
    fen: str
    depth: int
    lines: list[AnalysisLine]


def analysis_router(engine: Engine, settings: EngineConfig) -> APIRouter:
    router = APIRouter(prefix="/api/analysis")

    @router.get("/defaults")
    def show_defaults() -> AnalysisDefaults:
        return AnalysisDefaults(depth=settings.analysis_depth, lines=settings.analysis_lines)

    @router.post("")
    async def analyse_position(
        request: AnalysisRequest, connection: Request
    ) -> PositionAnalysis:
        """Analyse a position for as long as the reader stays connected."""
        board = parse_position(request.fen)
        abandonment = Abandonment()
        watcher = asyncio.create_task(_abandon_when_the_reader_leaves(connection, abandonment))
        try:
            # In a thread: the engine blocks until the analysis is ready.
            analysis = await run_in_threadpool(
                engine.analyse, board, request.depth, request.lines, abandonment
            )
        except (AnalysisAbandoned, EngineError) as error:
            # Nobody reads the answer to an abandoned analysis.
            raise HTTPException(503, detail=str(error)) from error
        finally:
            watcher.cancel()
        return PositionAnalysis(
            fen=request.fen,
            depth=request.depth,
            lines=[_describe(board, line) for line in analysis.lines],
        )

    return router


async def _abandon_when_the_reader_leaves(
    connection: Request, abandonment: Abandonment
) -> None:
    # The body has been read, so only the end of the connection is still to come.
    while (await connection.receive())["type"] != "http.disconnect":
        pass
    abandonment.abandon()


def _describe(board: chess.Board, line: Line) -> AnalysisLine:
    score = line.score.white()
    return AnalysisLine(
        score=Evaluation(cp=score.score(), mate=score.mate()),
        moves=played_moves(board, line.moves),
    )

"""Routes that analyse a position with the engine."""

import chess
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from chess_analysis.config import AnalysisDepth, AnalysisLineCount
from chess_analysis.engine import Engine, EngineError, Line
from chess_analysis.notation import NamedMove, played_moves
from chess_analysis.web.notation import parse_position


class AnalysisRequest(BaseModel):
    fen: str
    depth: AnalysisDepth
    lines: AnalysisLineCount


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


def analysis_router(engine: Engine) -> APIRouter:
    router = APIRouter(prefix="/api/analysis")

    @router.post("")
    def analyse_position(request: AnalysisRequest) -> PositionAnalysis:
        board = parse_position(request.fen)
        try:
            analysis = engine.analyse(board, request.depth, request.lines)
        except EngineError as error:
            raise HTTPException(503, detail=str(error)) from error
        return PositionAnalysis(
            fen=request.fen,
            depth=request.depth,
            lines=[_describe(board, line) for line in analysis.lines],
        )

    return router


def _describe(board: chess.Board, line: Line) -> AnalysisLine:
    score = line.score.white()
    return AnalysisLine(
        score=Evaluation(cp=score.score(), mate=score.mate()),
        moves=played_moves(board, line.moves),
    )

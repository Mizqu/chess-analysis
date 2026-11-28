"""Routes that describe a position: its legal moves and what people played in it."""

import chess
from fastapi import APIRouter
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from chess_analysis.explorer import Explorer, ExplorerError, OpeningName, PositionStatistics
from chess_analysis.notation import LineMove, line_moves
from chess_analysis.web.notation import parse_position


class MoveRow(BaseModel):
    uci: str
    san: str
    games: int
    share: float
    white: int
    draws: int
    black: int
    opening: OpeningName | None


class StatisticsTable(BaseModel):
    games: int
    white: int
    draws: int
    black: int
    opening: OpeningName | None
    moves: list[MoveRow]


class ExplorerFailure(BaseModel):
    kind: str
    message: str


class PositionDescription(BaseModel):
    fen: str
    legal_moves: list[LineMove]
    # Both are null when only the cache was asked and it does not hold the position.
    statistics: StatisticsTable | None
    error: ExplorerFailure | None


def _legal_moves(board: chess.Board) -> list[LineMove]:
    return [line_moves(board, [move])[0] for move in board.legal_moves]


def _table(statistics: PositionStatistics) -> StatisticsTable:
    return StatisticsTable(
        games=statistics.games,
        white=statistics.white,
        draws=statistics.draws,
        black=statistics.black,
        opening=statistics.opening,
        moves=[
            MoveRow(
                uci=move.uci,
                san=move.san,
                games=move.games,
                share=statistics.share(move),
                white=move.white,
                draws=move.draws,
                black=move.black,
                opening=move.opening,
            )
            for move in statistics.moves
        ],
    )


def positions_router(explorer: Explorer) -> APIRouter:
    router = APIRouter(prefix="/api/positions")

    # Asynchronous, so that an answer from the cache never queues behind requests
    # that wait for their turn at the explorer in the thread pool.
    @router.get("")
    async def describe_position(fen: str, cached_only: bool = False) -> PositionDescription:
        board = parse_position(fen)
        statistics = failure = None
        if cached_only:
            statistics = explorer.cached(board)
        else:
            # An explorer failure leaves the board usable, so it is part of the answer.
            try:
                statistics = await run_in_threadpool(explorer.statistics, board)
            except ExplorerError as error:
                failure = ExplorerFailure(kind=error.kind, message=str(error))
        return PositionDescription(
            fen=board.fen(),
            legal_moves=_legal_moves(board),
            statistics=None if statistics is None else _table(statistics),
            error=failure,
        )

    return router

"""Routes that describe a position: its legal moves and what people played in it."""

import chess
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from chess_analysis.explorer import Explorer, ExplorerError, OpeningName, PositionStatistics
from chess_analysis.web.openings import PlayedMove


class LegalMove(PlayedMove):
    # The position after the move, so that the board can show it at once.
    fen: str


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
    legal_moves: list[LegalMove]
    # Both are null when only the cache was asked and it does not hold the position.
    statistics: StatisticsTable | None
    error: ExplorerFailure | None


def _read_fen(fen: str) -> chess.Board:
    try:
        board = chess.Board(fen)
    except ValueError:
        board = None
    if board is None or not board.is_valid():
        raise HTTPException(status_code=422, detail=f"Niepoprawna pozycja FEN: {fen!r}")
    return board


def _legal_moves(board: chess.Board) -> list[LegalMove]:
    moves = []
    for move in list(board.legal_moves):
        san = board.san(move)
        board.push(move)
        moves.append(LegalMove(uci=move.uci(), san=san, fen=board.fen()))
        board.pop()
    return moves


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
        board = _read_fen(fen)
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

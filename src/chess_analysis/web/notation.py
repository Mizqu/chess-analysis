"""Chess notation of the HTTP interface: positions in FEN, moves in UCI and SAN."""

from collections.abc import Iterable

import chess
from fastapi import HTTPException
from pydantic import BaseModel


class PlayedMove(BaseModel):
    uci: str
    san: str


def played_moves(start: chess.Board, moves: Iterable[chess.Move]) -> list[PlayedMove]:
    """Name `moves`, played one after another from `start`."""
    board = start.copy(stack=False)
    return [PlayedMove(uci=move.uci(), san=board.san_and_push(move)) for move in moves]


def parse_position(fen: str) -> chess.Board:
    """The board of a FEN sent by a client; anything else is answered with 422."""
    try:
        board = chess.Board(fen)
    except ValueError as error:
        raise HTTPException(422, detail=f"Błędna pozycja FEN: {error}") from None
    if not board.is_valid():
        raise HTTPException(422, detail="Niemożliwa pozycja szachowa.")
    return board

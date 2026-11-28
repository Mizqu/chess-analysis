"""Positions sent by clients of the HTTP interface."""

import chess
from fastapi import HTTPException

from chess_analysis.notation import read_position


def parse_position(fen: str) -> chess.Board:
    """The board of a FEN sent by a client; anything else is answered with 422."""
    try:
        return read_position(fen)
    except ValueError as error:
        raise HTTPException(422, detail=str(error)) from None

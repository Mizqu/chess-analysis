"""Chess notation: positions in FEN, moves in UCI and SAN."""

from collections.abc import Iterable
from dataclasses import dataclass

import chess


@dataclass(frozen=True)
class NamedMove:
    uci: str
    san: str


@dataclass(frozen=True)
class LineMove(NamedMove):
    # The position after the move, so that a board can show it.
    fen: str


def read_position(fen: str) -> chess.Board:
    """The board of a FEN, or `ValueError` with a message for the user."""
    try:
        board = chess.Board(fen)
    except ValueError as error:
        raise ValueError(f"Błędna pozycja FEN: {error}") from None
    if not board.is_valid():
        raise ValueError("Niemożliwa pozycja szachowa.")
    return board


def read_uci_move(board: chess.Board, text: str) -> chess.Move:
    """The legal move on `board` written in UCI, or `ValueError`."""
    return _actual_move(board.parse_uci(text), text)


def read_move(board: chess.Board, text: str) -> chess.Move:
    """The legal move on `board` written in UCI or SAN, or `ValueError`."""
    try:
        return read_uci_move(board, text)
    except ValueError:
        return _actual_move(board.parse_san(text), text)


def named_move(board: chess.Board, move: chess.Move) -> NamedMove:
    return NamedMove(uci=move.uci(), san=board.san(move))


def played_moves(start: chess.Board, moves: Iterable[chess.Move]) -> list[NamedMove]:
    """Name `moves`, played one after another from `start`."""
    board = start.copy(stack=False)
    return [NamedMove(uci=move.uci(), san=board.san_and_push(move)) for move in moves]


def numbered_line(start: chess.Board, moves: Iterable[chess.Move]) -> str:
    """Moves played one after another from `start` in SAN: `8.Bd3 Bxd3` or `8...Bxd3 9.Qxd3`."""
    board = start.copy(stack=False)
    parts = []
    for index, move in enumerate(moves):
        number = ""
        if board.turn == chess.WHITE:
            number = f"{board.fullmove_number}."
        elif index == 0:
            number = f"{board.fullmove_number}..."
        parts.append(number + board.san_and_push(move))
    return " ".join(parts)


def line_moves(start: chess.Board, moves: Iterable[chess.Move]) -> tuple[LineMove, ...]:
    """Name `moves`, played one after another from `start`, with the position after each."""
    board = start.copy(stack=False)
    described = []
    for move in moves:
        san = board.san_and_push(move)
        described.append(LineMove(uci=move.uci(), san=san, fen=board.fen()))
    return tuple(described)


def _actual_move(move: chess.Move, text: str) -> chess.Move:
    # The null move ("0000", "--") parses on any board.
    if not move:
        raise ValueError(f"nielegalny ruch {text!r}")
    return move

"""Read positions and moves written in chess notation."""

import chess


def read_position(fen: str) -> chess.Board:
    """The board of a FEN, or `ValueError` with a message for the user."""
    try:
        board = chess.Board(fen)
    except ValueError as error:
        raise ValueError(f"Błędna pozycja FEN: {error}") from None
    if not board.is_valid():
        raise ValueError("Niemożliwa pozycja szachowa.")
    return board


def read_move(board: chess.Board, text: str) -> chess.Move:
    """The legal move on `board` written in UCI or SAN, or `ValueError`."""
    try:
        move = board.parse_uci(text)
    except ValueError:
        move = board.parse_san(text)
    # The null move ("0000", "--") parses on any board.
    if not move:
        raise ValueError(f"nielegalny ruch {text!r}")
    return move

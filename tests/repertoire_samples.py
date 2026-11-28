"""Repertoires written by hand, with the moves in SAN, for tests of what uses them."""

import chess
from repertoire_fakes import ENGLISH, board_after

from chess_analysis.config import Opening
from chess_analysis.notation import LineMove, line_moves
from chess_analysis.repertoire.model import Mistake, Repertoire, Variant


def san_line(start: chess.Board, text: str) -> tuple[LineMove, ...]:
    """The moves written in SAN, played from `start`."""
    board = start.copy()
    return line_moves(start, [board.push_san(san) for san in text.split()])


def mistake(after: str, move: str, punishment: str, *, share: float, loss: float, opening=ENGLISH):
    """A mistake in the position reached by the SAN moves `after` from the initial position."""
    board = board_after(after)
    [played, *reply] = san_line(board, f"{move} {punishment}")
    return Mistake(
        ply=board.ply() - opening.position().ply(),
        move=played,
        share=share,
        games=500,
        loss=loss,
        only_move=False,
        punishment=tuple(reply),
    )


def variant(name: str, line: str, *mistakes: Mistake, opening=ENGLISH, **changes) -> Variant:
    fields = {
        "id": name,
        "name": name,
        "share": 0.5,
        "low_data": False,
        "moves": san_line(opening.position(), line),
        "own_positions": (),
        "mistakes": mistakes,
    }
    return Variant(**(fields | changes))


def repertoire(*variants: Variant, opening: Opening = ENGLISH) -> Repertoire:
    start = opening.position()
    return Repertoire(
        opening_id=opening.id,
        color=opening.color,
        opening_moves=line_moves(start.root(), start.move_stack),
        start_fen=start.fen(),
        requested_variants=5,
        coverage=1.0,
        variants=variants,
    )

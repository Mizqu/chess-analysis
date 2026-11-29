"""The catalog position of a variant: where its main line shows what to aim for."""

import chess

from chess_analysis.notation import LineMove
from chess_analysis.repertoire.model import Repertoire, Variant


def catalog_position(repertoire: Repertoire, variant: Variant, position_move: int) -> chess.Board:
    """The position after the user's move `position_move` of the variant's main line.

    The move is counted by its number in the game. A line that does not reach it
    gives its last position.
    """
    return chess.Board(catalog_line(repertoire, variant, position_move)[-1].fen)


def catalog_line(
    repertoire: Repertoire, variant: Variant, position_move: int
) -> tuple[LineMove, ...]:
    """The moves from the initial position to the catalog position of the variant."""
    line = (*repertoire.opening_moves, *variant.moves)
    # The plies from the initial position: White's move of a number comes before Black's.
    plies = 2 * position_move - (1 if repertoire.color == "white" else 0)
    return line[:plies]

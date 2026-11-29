"""The positions that belong to the repertoire of an opening (games specification 4.9.4)."""

from collections.abc import Iterable

import chess

from chess_analysis.repertoire.model import Repertoire


def repertoire_positions(
    repertoire: Repertoire | None, chosen: Iterable[str]
) -> frozenset[str]:
    """The positions of the main lines and those in which the user saved a choice.

    A position is the first four fields of its FEN, so a transposition counts.
    `chosen` are the positions of the saved choices; `repertoire` is None while the
    opening is not built. A main line starts at the starting position of the
    opening, so the positions on the way there do not count.
    """
    positions = set(chosen)
    if repertoire is not None and repertoire.variants:
        main_lines = {repertoire.start_fen} | {
            move.fen for variant in repertoire.variants for move in variant.moves
        }
        positions.update(chess.Board(fen).epd() for fen in main_lines)
    return frozenset(positions)

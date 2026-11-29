"""Tell which configured opening a game belongs to (games specification 4.9.3)."""

from collections.abc import Sequence

import chess

from chess_analysis.config import Opening


def assigned_opening(
    openings: Sequence[Opening], color: str, moves: Sequence[chess.Move]
) -> str | None:
    """The id of the opening of a game that the user played with `color`, or None.

    `moves` are those of the game from the initial position. The game belongs to
    an opening of the user's colour whose moves it begins with; of several, to the
    one with the most moves.
    """
    best: tuple[int, str] | None = None
    for opening in openings:
        wanted = opening.position().move_stack
        if opening.color != color or list(moves[: len(wanted)]) != wanted:
            continue
        if best is None or len(wanted) > best[0]:
            best = len(wanted), opening.id
    return None if best is None else best[1]

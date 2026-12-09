"""How long each player thought over each move of a game."""

from collections.abc import Sequence

# The clocks of a game are written in tenths of a second; this hides the noise of
# subtracting them as floating-point numbers.
_DECIMALS = 3
_PLAYERS = 2


def spent_times(clocks: Sequence[float | None], increment: float | None) -> list[float | None]:
    """The seconds spent on each move, from the clock after each move of the game.

    `clocks` run from the first move, White's, and are None for a move without one.
    `increment` is the seconds a move gives back, None when the time control cannot be
    read. A move costs the mover's clock after their previous move, minus the clock
    after this one, plus the increment, and never less than 0. A player's first move
    costs 0. A move has None when its clock, or the mover's previous one, is unknown,
    and, apart from the first moves, when `increment` is.
    """
    spent: list[float | None] = []
    for ply, clock in enumerate(clocks):
        if clock is None:
            spent.append(None)
        elif ply < _PLAYERS:
            spent.append(0)
        elif (before := clocks[ply - _PLAYERS]) is None or increment is None:
            spent.append(None)
        else:
            spent.append(max(0, round(before - clock + increment, _DECIMALS)))
    return spent

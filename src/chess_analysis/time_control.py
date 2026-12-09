"""The time control of a game as chess.com writes it."""

import re

# Seconds for the game with an increment for each move ("180", "180+2", "30+0.5"), or a
# number of moves and the seconds for them, which daily games give ("1/86400").
_TIME_CONTROL = re.compile(
    r"(?P<base>\d+)(?:\+(?P<increment>\d+(?:\.\d+)?))?|(?P<moves>\d+)/(?P<seconds>\d+)",
    re.ASCII,
)


def increment_per_move(time_control: str) -> float | None:
    """The seconds a move adds to the mover's clock; None when `time_control` cannot be read.

    A time control that gives no increment, and a daily one, add 0.
    """
    found = _TIME_CONTROL.fullmatch(time_control)
    if found is None:
        return None
    return float(found["increment"] or 0)

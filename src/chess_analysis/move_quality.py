"""Judge moves by the expected result that follows from engine evaluations."""

import math
from collections.abc import Sequence

import chess
from chess.engine import Cp, PovScore

# The winning-chances formula used by Lichess.
_WINNING_CHANCES_SLOPE = 0.00368208
# A position has only one good move when the second best one loses at least this much.
_ONLY_MOVE_LOSS = 0.10


def expected_score(score: PovScore, side: chess.Color) -> float:
    """The expected result (0 to 1) of `side` in a position evaluated as `score`."""
    seen = score.pov(side)
    if seen.is_mate():
        # The order of scores also covers a mate already on the board.
        return 1.0 if seen > Cp(0) else 0.0
    return 1 / (1 + math.exp(-_WINNING_CHANCES_SLOPE * seen.score()))


def move_loss(best: PovScore, move: PovScore, side: chess.Color) -> float:
    """What `side` gives up when `move` is its evaluation instead of `best`.

    Negative when `move` is the better evaluation, which two different analyses
    can report.
    """
    return expected_score(best, side) - expected_score(move, side)


def is_mistake(
    *, share: float, games: int, loss: float, min_share: float, min_games: int, min_loss: float
) -> bool:
    """Whether a move is a mistake that people play often enough to matter."""
    return share >= min_share and games >= min_games and loss >= min_loss


def has_only_one_move(replies: Sequence[PovScore], side: chess.Color) -> bool:
    """Whether `side`, to move, has only one good reply.

    `replies` are the evaluations of the engine's lines, best first, from an
    analysis that asked for at least two lines: a single evaluation therefore
    means a single legal move.
    """
    if len(replies) < 2:
        return len(replies) == 1
    return move_loss(replies[0], replies[1], side) >= _ONLY_MOVE_LOSS

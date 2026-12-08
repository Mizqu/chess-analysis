"""How accurately each side played a game, from the evaluations of its positions
(game accuracy specification 4.1).

The games start from the initial position, so White made the first move. The
constants are fitted to the accuracy that chess.com shows; calibration changes
them here (specification 4.5).
"""

import math
from collections.abc import Callable, Sequence
from itertools import pairwise

import chess
from pydantic import BaseModel, ConfigDict

from chess_analysis.game_collection.analyses import PositionEvaluation

# The slope of the win percentage, per centipawn.
K = 0.00241
# An evaluation counts as no more than this many centipawns, and a mate as that many.
CP_LIMIT = 1000
# How fast the accuracy of a move falls, per point of win percentage that it loses.
DECAY = 0.124
# Of the power mean over the moves of a player.
EXPONENT = 0.18
# The least accuracy of a move that the mean takes.
FLOOR = 5


class GameAccuracy(BaseModel):
    """From `FLOOR` to 100, unrounded; null for a side that made no move."""

    model_config = ConfigDict(frozen=True)

    white: float | None
    black: float | None


def game_accuracy(
    positions: Sequence[PositionEvaluation], final_board: Callable[[], chess.Board]
) -> GameAccuracy:
    """The accuracy of both sides; the arguments are those of `move_accuracies`."""
    moves = move_accuracies(positions, final_board)
    return GameAccuracy(white=player_accuracy(moves[::2]), black=player_accuracy(moves[1::2]))


def move_accuracies(
    positions: Sequence[PositionEvaluation], final_board: Callable[[], chess.Board]
) -> list[float]:
    """The accuracy of every move of a game, in order.

    `positions` are the evaluations from the initial position, one more than the
    moves. `final_board` gives the board after the last move; it is asked for only
    when that position has no evaluation, because the game ends there by mate or
    stalemate.
    """
    # White's win percentage in every position. Black's is what it leaves of 100, so
    # a move of Black loses what White gains by it.
    chances = [win_percentage(_centipawns(position, final_board)) for position in positions]
    return [
        move_accuracy(max(0.0, before - after if number % 2 == 0 else after - before))
        for number, (before, after) in enumerate(pairwise(chances))
    ]


def win_percentage(cp: float) -> float:
    """The chance, from 0 to 100, of the side from whose point of view `cp` is."""
    limited = max(-CP_LIMIT, min(CP_LIMIT, cp))
    return 100 / (1 + math.exp(-K * limited))


def move_accuracy(loss: float) -> float:
    """Of a move that loses `loss` points of win percentage, not less than 0."""
    return 100 * math.exp(-DECAY * loss)


def player_accuracy(accuracies: Sequence[float]) -> float | None:
    """The accuracy of the moves of one side as one number; None without a move."""
    if not accuracies:
        return None
    total = math.fsum(max(FLOOR, accuracy) ** EXPONENT for accuracy in accuracies)
    mean = (total / len(accuracies)) ** (1 / EXPONENT)
    # The rounding of the powers may step just outside the range of the moves.
    return float(max(FLOOR, min(100, mean)))


def _centipawns(position: PositionEvaluation, final_board: Callable[[], chess.Board]) -> int:
    """The evaluation of `position` from White's point of view, a mate as `CP_LIMIT`."""
    if position.mate is not None:
        return CP_LIMIT if position.mate > 0 else -CP_LIMIT
    if position.cp is not None:
        return position.cp
    board = final_board()
    if not board.is_checkmate():
        # Stalemate.
        return 0
    # The side to move is the one that was mated.
    return -CP_LIMIT if board.turn == chess.WHITE else CP_LIMIT

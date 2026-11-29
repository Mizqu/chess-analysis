"""Put a move in a category from the analyses around it (specification 4.4).

The categories look at what the move loses in expected result, at the material at
the end of the engine's lines, at mates, at the opponent's move before it and at
whether it is a book move.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

import chess
import chess.engine

from chess_analysis.config import ClassificationConfig
from chess_analysis.engine import Analysis
from chess_analysis.move_quality import move_loss
from chess_analysis.opening_book import BookStatus

_PIECE_VALUES = {
    chess.PAWN: 1,
    chess.KNIGHT: 3,
    chess.BISHOP: 3,
    chess.ROOK: 5,
    chess.QUEEN: 9,
}


class Category(StrEnum):
    BOOK = "book"
    BEST = "best"
    GOOD = "good"
    INACCURACY = "inaccuracy"
    MISTAKE = "mistake"
    BLUNDER = "blunder"
    MISS = "miss"


@dataclass(frozen=True)
class Classification:
    category: Category
    # What the move gives up in expected result (0 to 1).
    loss: float
    # Whether the move was judged without knowing if it is a book move.
    book_unknown: bool


def classify_move(
    board: chess.Board,
    move: chess.Move,
    before: Analysis,
    after: Analysis,
    settings: ClassificationConfig,
    *,
    book: BookStatus,
    earlier: Analysis | None = None,
) -> Classification:
    """Judge `move`, a legal move on `board`, by the first lines of the analyses.

    `before` is the analysis of `board` and `after` the one of the position after the
    move, which has no lines when the move ends the game by mate or stalemate.
    `earlier` is the analysis of the position before the opponent's move that led to
    `board`; without it that move does not count as a mistake. Raises `ValueError`
    when `after` has no lines although the game goes on.
    """
    side = board.turn
    best = before.lines[0]
    after_score = _score_after(board, move, after)
    loss = max(0.0, move_loss(best.score, after_score, side))
    horizon = settings.material_horizon_plies
    reply = after.lines[0].moves if after.lines else ()
    lost = -_material_change(board, (move, *reply), horizon, side)
    loses_material = lost >= settings.material_loss_points
    gain = _material_change(board, best.moves, horizon, side)
    # The opponent's move that led to `board`, judged by the same measure of loss.
    opponent_erred = earlier is not None and (
        move_loss(earlier.lines[0].score, best.score, not side) > settings.inaccuracy_max_loss
    )

    # The first rule that holds decides (specification 4.4.3).
    if book is BookStatus.BOOK:
        category = Category.BOOK
    elif move == best.move:
        category = Category.BEST
    elif loss > settings.mistake_max_loss and (
        loses_material or _allows_mate(best.score, after_score, side)
    ):
        category = Category.BLUNDER
    elif (
        loss > settings.inaccuracy_max_loss
        and not loses_material
        and (gain >= settings.miss_material_gain or opponent_erred)
    ):
        category = Category.MISS
    elif loss > settings.inaccuracy_max_loss:
        category = Category.MISTAKE
    elif loss > settings.good_max_loss:
        category = Category.INACCURACY
    else:
        category = Category.GOOD
    return Classification(category, loss, book_unknown=book is BookStatus.UNKNOWN)


def _score_after(board: chess.Board, move: chess.Move, after: Analysis) -> chess.engine.PovScore:
    """The evaluation of the position after `move`, also when the game ends there."""
    if after.lines:
        return after.lines[0].score
    position = board.copy(stack=False)
    position.push(move)
    if position.is_checkmate():
        return chess.engine.PovScore(chess.engine.MateGiven, board.turn)
    if position.is_stalemate():
        return chess.engine.PovScore(chess.engine.Cp(0), board.turn)
    raise ValueError(f"brak analizy pozycji po ruchu: {position.fen()}")


def _allows_mate(
    before: chess.engine.PovScore, after: chess.engine.PovScore, side: chess.Color
) -> bool:
    """Whether the opponent of `side` has a mate after the move and had none before it."""

    def mated(score: chess.engine.PovScore) -> bool:
        seen = score.pov(side)
        return seen.is_mate() and seen < chess.engine.Cp(0)

    return mated(after) and not mated(before)


def _material(board: chess.Board, side: chess.Color) -> int:
    """The value of `side`'s pieces less the value of the opponent's."""
    return sum(
        value * (len(board.pieces(piece, side)) - len(board.pieces(piece, not side)))
        for piece, value in _PIECE_VALUES.items()
    )


def _material_change(
    board: chess.Board, line: Sequence[chess.Move], horizon: int, side: chess.Color
) -> int:
    """How `side`'s material changes along `line`, played from `board`.

    The line is cut after `horizon` plies, except that an exchange running over the
    cut is followed: a capture that directly follows a kept capture is kept too.
    """
    position = board.copy(stack=False)
    capturing = False
    for ply, move in enumerate(line):
        captures = position.is_capture(move)
        if ply >= horizon and not (capturing and captures):
            break
        position.push(move)
        capturing = captures
    return _material(position, side) - _material(board, side)

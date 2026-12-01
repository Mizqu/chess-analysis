"""Put a move in a category from the analyses around it (position games
specification 4.8).

The categories look at what the move loses in expected result, at the material at
the end of the engine's lines, at mates, at the opponent's move before it and at
whether it is a book move. A brilliant and a great move also depend on the pieces
that the move gives up and on how much better it is than any other move, which an
analysis of the position with two lines tells. `needs_second_line` says for which
moves that analysis can make a difference.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

import chess
import chess.engine

from chess_analysis.config import ClassificationConfig
from chess_analysis.engine import Analysis, Line
from chess_analysis.move_quality import expected_score, move_loss
from chess_analysis.opening_book import BookStatus

_PIECE_VALUES = {
    chess.PAWN: 1,
    chess.KNIGHT: 3,
    chess.BISHOP: 3,
    chess.ROOK: 5,
    chess.QUEEN: 9,
}
# The pieces whose loss can be a sacrifice.
_SACRIFICEABLE = (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN)
# The version of the rules of this module, which a stored analysis of a game keeps
# beside the categories that the rules gave.
CATEGORIES_VERSION = 3


class Category(StrEnum):
    BOOK = "book"
    BRILLIANT = "brilliant"
    GREAT = "great"
    BEST = "best"
    EXCELLENT = "excellent"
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
    two_lines: Analysis | None = None,
) -> Classification:
    """Judge `move`, a legal move on `board`, by the analyses around it.

    `before` is the analysis of `board` and `after` the one of the position after the
    move, which has no lines when the move ends the game by mate or stalemate; of
    both the first line counts. `earlier` is the analysis of the position before the
    opponent's move that led to `board`; without it that move does not count as a
    mistake. `two_lines` is the analysis of `board` with two lines, as deep as
    `before`; without it a move that needs it (`needs_second_line`) is neither
    brilliant nor great. The move stack of `board` tells the opponent's move that
    led to it; without one the move takes nothing back, and only the piece that it
    moves can be sacrificed. Raises `ValueError` when `after` has no lines although
    the game goes on.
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

    # The first rule that holds decides (specification 4.8).
    if book is BookStatus.BOOK:
        category = Category.BOOK
    elif _is_brilliant(board, move, best, after_score, loss, two_lines, settings):
        category = Category.BRILLIANT
    elif _is_great(board, move, best, two_lines, settings):
        category = Category.GREAT
    elif move == best.move:
        category = Category.BEST
    elif loss <= settings.excellent_max_loss:
        category = Category.EXCELLENT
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


def needs_second_line(
    board: chess.Board,
    move: chess.Move,
    before: Analysis,
    after: Analysis,
    settings: ClassificationConfig,
    *,
    book: BookStatus,
) -> bool:
    """Whether the category of `move` can depend on an analysis of `board` with two
    lines (specification 4.8.4); the arguments are those of `classify_move`.

    That is so for the engine's own move, out of the book and not the only legal one,
    when it may be brilliant or great. Raises `ValueError` as `classify_move` does.
    """
    best = before.lines[0]
    if book is BookStatus.BOOK or move != best.move or board.legal_moves.count() < 2:
        return False
    # The first line cannot be better than another by more than its expected result.
    may_be_great = (
        expected_score(best.score, board.turn) >= settings.great_min_gap
        and not _is_simple_recapture(board, move)
    )
    return may_be_great or _is_sound_sacrifice(
        board, move, _score_after(board, move, after), settings
    )


def _is_brilliant(
    board: chess.Board,
    move: chess.Move,
    best: Line,
    after_score: chess.engine.PovScore,
    loss: float,
    two_lines: Analysis | None,
    settings: ClassificationConfig,
) -> bool:
    """A sound sacrifice, about as good as the best move, where nothing else was
    winning anyway (specification 4.8.2).
    """
    if move != best.move:
        if loss > settings.excellent_max_loss:
            return False
        alternative = best
    elif two_lines is None:
        return False
    else:
        alternative = next((line for line in two_lines.lines if line.move != move), None)
    return (
        alternative is not None
        and expected_score(alternative.score, board.turn) < settings.brilliant_max_alternative
        and _is_sound_sacrifice(board, move, after_score, settings)
    )


def _is_great(
    board: chess.Board,
    move: chess.Move,
    best: Line,
    two_lines: Analysis | None,
    settings: ClassificationConfig,
) -> bool:
    """The best move, clearly better than any other, and more than taking back
    (specification 4.8.3).
    """
    if two_lines is None or len(two_lines.lines) < 2:
        return False
    first, second = two_lines.lines[:2]
    gap = expected_score(first.score, board.turn) - expected_score(second.score, board.turn)
    return (
        move == best.move == first.move
        and board.legal_moves.count() >= 2
        and gap >= settings.great_min_gap
        and not _is_simple_recapture(board, move)
    )


def _is_simple_recapture(board: chess.Board, move: chess.Move) -> bool:
    """Whether `move` captures on the square where the opponent has just captured."""
    if not board.move_stack or not board.is_capture(move):
        return False
    previous = board.copy(stack=1)
    last = previous.pop()
    return previous.is_capture(last) and move.to_square == last.to_square


def _is_sound_sacrifice(
    board: chess.Board,
    move: chess.Move,
    after_score: chess.engine.PovScore,
    settings: ClassificationConfig,
) -> bool:
    """Whether `move` gives a piece up and still leaves its side a good enough result."""
    return (
        expected_score(after_score, board.turn) >= settings.brilliant_min_result
        and _is_sacrifice(board, move, settings.brilliant_min_sacrifice)
    )


def _is_sacrifice(board: chess.Board, move: chess.Move, points: int) -> bool:
    """Whether `move` leaves the opponent a piece to win (specification 4.8.1).

    The opponent has to win at least `points` more on the square of the piece than
    `move` takes. The piece is the one that moves, or one that the opponent could not
    win that much with before its last move, so that a piece counts only once. The
    second kind counts only when some legal move gives no piece up: where every move
    loses one (a fork), the loss was forced and nothing was sacrificed. A move that
    gives check does not count as one that gives nothing up, because the opponent
    answers it and the piece is still there afterwards. A piece that `move` promotes
    to is not given up by it.
    """
    # The position after the previous move of the side, the opponent to move; unknown
    # without the opponent's move that led to `board`.
    previous = None
    if board.move_stack:
        previous = board.copy(stack=1)
        previous.pop()
    given_up = _pieces_given_up(board, move, points, previous)
    if move.to_square in given_up:
        return True
    return bool(given_up) and any(
        not board.gives_check(other) and not _pieces_given_up(board, other, points, previous)
        for other in board.legal_moves
    )


def _pieces_given_up(
    board: chess.Board, move: chess.Move, points: int, previous: chess.Board | None
) -> set[chess.Square]:
    """The squares of the pieces that `move` gives up, before the loss is judged forced."""
    side = board.turn
    taken = _captured_value(board, move)
    position = board.copy(stack=False)
    position.push(move)
    squares = set()
    for piece in _SACRIFICEABLE:
        for square in position.pieces(piece, side):
            if move.promotion and square == move.to_square:
                continue
            if _exchange_gain(position, square) - taken < points:
                continue
            if square == move.to_square or (
                previous is not None and _exchange_gain(previous, square) < points
            ):
                squares.add(square)
    return squares


def _exchange_gain(board: chess.Board, square: chess.Square, enough: float = math.inf) -> int:
    """The most material that the side to move wins by capturing on `square`.

    Both sides capture there in turn with legal moves, and each may stop; zero when
    no capture pays. A gain of `enough` or more need not be the largest one. `board`
    is used for the search and left as it was.
    """
    gain = 0
    for capture in list(board.generate_legal_captures(to_mask=chess.BB_SQUARES[square])):
        if gain >= enough:
            break
        won = _captured_value(board, capture)
        if capture.promotion:
            won += _PIECE_VALUES[capture.promotion] - _PIECE_VALUES[chess.PAWN]
        # The reply cannot add to what the capture wins.
        if won <= gain:
            continue
        board.push(capture)
        # The capture adds to `gain` only if the reply wins less than the difference.
        gain = max(gain, won - _exchange_gain(board, square, won - gain))
        board.pop()
    return gain


def _captured_value(board: chess.Board, move: chess.Move) -> int:
    """The value of what `move` captures on `board`; zero when it captures nothing."""
    if board.is_en_passant(move):
        return _PIECE_VALUES[chess.PAWN]
    return _PIECE_VALUES.get(board.piece_type_at(move.to_square), 0)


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

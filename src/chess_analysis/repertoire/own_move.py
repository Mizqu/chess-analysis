"""Recommend the user's move in a position (specification 4.1)."""

from dataclasses import dataclass
from fractions import Fraction

import chess

from chess_analysis.config import RepertoireConfig
from chess_analysis.engine import Analysis, Engine
from chess_analysis.explorer import MoveStatistics, PositionStatistics
from chess_analysis.move_quality import move_loss


@dataclass(frozen=True)
class Recommendation:
    move: chess.Move
    out_of_practice: bool
    # The frequently played moves with their losses, in the explorer's order.
    candidates: tuple[tuple[chess.Move, float], ...]
    # The analysis that judged them; it holds the engine's best move.
    analysis: Analysis


def recommend(
    board: chess.Board,
    statistics: PositionStatistics,
    engine: Engine,
    depth: int,
    settings: RepertoireConfig,
) -> Recommendation:
    """The move with the best results among the good ones that people often play.

    `board` has a legal move. When no frequently played move is good enough, the
    recommendation is the engine's best move, marked as out of practice.
    """
    frequent = [
        entry
        for entry in statistics.moves
        if entry.games >= settings.min_move_games
        and statistics.share(entry) >= settings.min_own_move_share
    ]
    moves = [chess.Move.from_uci(entry.uci) for entry in frequent]
    if moves:
        analysis = engine.evaluate_moves(board, depth, moves)
    else:
        analysis = engine.analyse(board, depth, 1)
    candidates = tuple((move, _loss(analysis, move, board.turn)) for move in moves)
    admissible = [
        (entry, move)
        for entry, (move, loss) in zip(frequent, candidates, strict=True)
        if loss <= settings.max_own_move_loss
    ]
    if not admissible:
        return Recommendation(analysis.lines[0].move, True, candidates, analysis)
    _, best = min(
        admissible,
        key=lambda item: (-_result(item[0], board.turn), -item[0].games, item[0].uci),
    )
    return Recommendation(best, False, candidates, analysis)


def loss_of(
    board: chess.Board,
    move: chess.Move,
    recommendation: Recommendation,
    engine: Engine,
    depth: int,
) -> float:
    """What any legal move loses in the position of `recommendation`."""
    analysis = recommendation.analysis
    if all(line.move != move for line in analysis.lines):
        return judged_loss(board, move, engine, depth)
    return _loss(analysis, move, board.turn)


def judged_loss(board: chess.Board, move: chess.Move, engine: Engine, depth: int) -> float:
    """What a legal move loses, from an analysis of it together with the engine's best move."""
    return _loss(engine.evaluate_moves(board, depth, [move]), move, board.turn)


def _loss(analysis: Analysis, move: chess.Move, side: chess.Color) -> float:
    line = next(line for line in analysis.lines if line.move == move)
    return move_loss(analysis.lines[0].score, line.score, side)


def _result(entry: MoveStatistics, side: chess.Color) -> Fraction:
    """The points per game of `side`; exact, so that equal results tie."""
    wins = entry.white if side == chess.WHITE else entry.black
    return Fraction(2 * wins + entry.draws, 2 * entry.games)

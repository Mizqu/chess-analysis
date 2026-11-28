"""Find the opponent's mistakes along a main line (specification 4.3)."""

import threading
from collections.abc import Sequence
from dataclasses import dataclass

import chess

from chess_analysis.config import RepertoireConfig
from chess_analysis.engine import Engine
from chess_analysis.explorer import MoveStatistics
from chess_analysis.move_quality import has_only_one_move, is_mistake, move_loss
from chess_analysis.notation import line_moves
from chess_analysis.repertoire.model import Mistake, without_history
from chess_analysis.repertoire.variants import Statistics

_PUNISHMENT_PLIES = 6
_LISTED_MISTAKES = 5
# "Only one move" compares the two best replies.
_REPLY_LINES = 2


@dataclass(frozen=True)
class _Found:
    ply: int
    board: chess.Board
    entry: MoveStatistics
    share: float
    loss: float


def find_mistakes(
    positions: Sequence[chess.Board],
    color: chess.Color,
    settings: RepertoireConfig,
    statistics: Statistics,
    engine: Engine,
    depth: int,
    abandoned: threading.Event,
) -> tuple[Mistake, ...]:
    """The mistakes in `positions`, those of a main line, that matter most.

    `color` is the user's. The mistakes are ordered by share times loss. Setting
    `abandoned` ends the search early, with a result that is of no use.
    """
    found: dict[tuple[str, str], _Found] = {}
    for ply, board in enumerate(positions):
        if abandoned.is_set():
            return ()
        if board.turn == color or board.is_game_over():
            continue
        for mistake in _in_position(ply, board, settings, statistics, engine, depth):
            # A line that repeats a position lists its mistakes once.
            found.setdefault((board.epd(), mistake.entry.uci), mistake)
    ranked = sorted(
        found.values(),
        key=lambda mistake: (-mistake.share * mistake.loss, mistake.ply, mistake.entry.uci),
    )
    return tuple(
        _with_punishment(mistake, color, engine, depth)
        for mistake in ranked[:_LISTED_MISTAKES]
        if not abandoned.is_set()
    )


def _in_position(
    ply: int,
    board: chess.Board,
    settings: RepertoireConfig,
    statistics: Statistics,
    engine: Engine,
    depth: int,
) -> list[_Found]:
    position = statistics(board)
    # Only moves that are frequent enough are worth the engine's time.
    frequent = [
        entry
        for entry in position.moves
        if entry.games >= settings.min_move_games
        and position.share(entry) >= settings.min_mistake_share
    ]
    if not frequent:
        return []
    moves = [chess.Move.from_uci(entry.uci) for entry in frequent]
    lines = engine.evaluate_moves(without_history(board), depth, moves).lines
    scores = {line.move: line.score for line in lines}
    mistakes = []
    for entry, move in zip(frequent, moves, strict=True):
        share = position.share(entry)
        loss = move_loss(lines[0].score, scores[move], board.turn)
        if is_mistake(
            share=share,
            games=entry.games,
            loss=loss,
            min_share=settings.min_mistake_share,
            min_games=settings.min_move_games,
            min_loss=settings.opponent_mistake_loss,
        ):
            mistakes.append(_Found(ply, board, entry, share, loss))
    return mistakes


def _with_punishment(mistake: _Found, color: chess.Color, engine: Engine, depth: int) -> Mistake:
    move = chess.Move.from_uci(mistake.entry.uci)
    [described] = line_moves(mistake.board, [move])
    after = mistake.board.copy(stack=False)
    after.push(move)
    # No lines when the mistake ends the game.
    replies = engine.analyse(without_history(after), depth, _REPLY_LINES).lines
    punishment = replies[0].moves[:_PUNISHMENT_PLIES] if replies else ()
    return Mistake(
        ply=mistake.ply,
        move=described,
        share=mistake.share,
        games=mistake.entry.games,
        loss=mistake.loss,
        only_move=has_only_one_move([reply.score for reply in replies], color),
        punishment=line_moves(after, punishment),
    )

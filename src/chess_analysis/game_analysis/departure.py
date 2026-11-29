"""Tell where a game leaves the repertoire of its opening (games specification 4.9.4).

The repertoire holds the positions of the main lines and those in which the user
saved a choice, whatever order of moves reaches them. In such a position the
repertoire goes on with the user's choice or, on a main line, with the recommended
move; a position of the opponent goes on when a main line has a move after it. A
game is followed from the starting position of the opening until it makes another
move there, or until the repertoire does not go on.

Nothing here is stored: the answer follows the repertoire and the choices as they
are now.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

import chess
from pydantic import BaseModel

from chess_analysis.config import Opening
from chess_analysis.notation import LineMove, line_moves
from chess_analysis.repertoire.model import Repertoire
from chess_analysis.repertoire.positions import repertoire_positions


class Departure(BaseModel):
    # "followed": the game stays in the repertoire as far as the repertoire or the game goes.
    kind: Literal["own_move", "opponent_move", "followed"]
    # How many moves of the game, counted from its first one, stay in the
    # repertoire: the index of the departing move among the moves of the game.
    ply: int
    # The number of the departing move, or of the last move that stays.
    move_number: int
    # The departing move; null when the game followed the repertoire.
    played: LineMove | None = None
    # What the repertoire plays instead of the user's departing move.
    repertoire_move: LineMove | None = None
    # How to answer the opponent's departing move, from the position after it: the
    # punishment of a listed mistake, or else the best move of the game's analysis.
    reply: tuple[LineMove, ...] = ()
    reply_source: Literal["punishment", "analysis"] | None = None


@dataclass(frozen=True)
class _Lines:
    """The main lines of a repertoire, by position."""

    # The positions from which a line has a further move.
    continuing: frozenset[str]
    # The recommended move of the user's positions, in UCI.
    recommended: Mapping[str, str]
    # The punishments of the listed mistakes, by position and mistake in UCI.
    punishments: Mapping[tuple[str, str], tuple[LineMove, ...]]


def find_departure(
    opening: Opening,
    repertoire: Repertoire | None,
    choices: Mapping[str, str],
    moves: Sequence[chess.Move],
    best_moves: Sequence[str | None],
) -> Departure | None:
    """Where a game of `opening` leaves its repertoire; None while there is none.

    `moves` are those of the game from the initial position, and begin with the
    moves of the opening. `choices` maps a position (the first four FEN fields) to
    the user's move in UCI. `best_moves` holds for each position of the game, from
    the initial one, the engine's best move in UCI, or None where it is not known.
    """
    if repertoire is None or not repertoire.variants:
        return None
    positions = repertoire_positions(repertoire, choices)
    lines = _read(repertoire)
    color = chess.WHITE if opening.color == "white" else chess.BLACK
    start = len(opening.position().move_stack)
    board = chess.Board()
    for move in moves[:start]:
        board.push(move)

    ply = start
    while ply < len(moves) and (here := board.epd()) in positions:
        move = moves[ply]
        if board.turn == color:
            expected = choices.get(here)
            if expected is None and here in lines.continuing:
                expected = lines.recommended.get(here)
            if expected is None:
                break
            if move.uci() != expected:
                return _own_move(board, ply, move, chess.Move.from_uci(expected))
        else:
            if here not in lines.continuing:
                break
            after = board.copy(stack=False)
            after.push(move)
            if after.epd() not in positions:
                return _opponent_move(board, ply, move, lines, best_moves[ply + 1])
        board.push(move)
        ply += 1
    # The move with the index `ply - 1` is the last one that stays.
    return Departure(kind="followed", ply=ply, move_number=(ply - 1) // 2 + 1)


def _own_move(board: chess.Board, ply: int, move: chess.Move, expected: chess.Move) -> Departure:
    [played] = line_moves(board, [move])
    [repertoire_move] = line_moves(board, [expected])
    return Departure(
        kind="own_move",
        ply=ply,
        move_number=board.fullmove_number,
        played=played,
        repertoire_move=repertoire_move,
    )


def _opponent_move(
    board: chess.Board, ply: int, move: chess.Move, lines: _Lines, best: str | None
) -> Departure:
    [played] = line_moves(board, [move])
    after = board.copy(stack=False)
    after.push(move)
    punishment = lines.punishments.get((board.epd(), move.uci()))
    if punishment is not None:
        source, reply = "punishment", [chess.Move.from_uci(step.uci) for step in punishment]
    elif best is not None:
        source, reply = "analysis", [chess.Move.from_uci(best)]
    else:
        source, reply = None, []
    return Departure(
        kind="opponent_move",
        ply=ply,
        move_number=board.fullmove_number,
        played=played,
        # Named from the game's position, whose move numbers may differ from the line's.
        reply=line_moves(after, reply),
        reply_source=source,
    )


def _read(repertoire: Repertoire) -> _Lines:
    continuing: set[str] = set()
    recommended: dict[str, str] = {}
    punishments: dict[tuple[str, str], tuple[LineMove, ...]] = {}
    for variant in repertoire.variants:
        # By ply: the position before the move of that index, and the last one.
        fens = [repertoire.start_fen, *(move.fen for move in variant.moves)]
        line = [chess.Board(fen).epd() for fen in fens]
        continuing.update(line[:-1])
        for own in variant.own_positions:
            recommended[line[own.ply]] = own.recommended.uci
        for mistake in variant.mistakes:
            punishments[line[mistake.ply], mistake.move.uci] = mistake.punishment
    return _Lines(frozenset(continuing), recommended, punishments)

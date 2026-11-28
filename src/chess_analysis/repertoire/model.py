"""A repertoire: the variants built for an opening, with everything shown about them.

Positions are FEN, moves carry UCI and SAN. A `ply` counts the moves of a main
line played before a position, so 0 is the starting position of the opening.
"""

from collections.abc import Iterable
from typing import Literal

import chess
from pydantic import BaseModel, ConfigDict


class _Record(BaseModel):
    model_config = ConfigDict(frozen=True)


class NamedMove(_Record):
    uci: str
    san: str


class LineMove(NamedMove):
    # The position after the move.
    fen: str


class CandidateMove(NamedMove):
    loss: float


class OwnPosition(_Record):
    """A position of a main line in which the user moves."""

    ply: int
    recommended: NamedMove
    # The recommended move is the engine's: no frequently played move is good enough.
    out_of_practice: bool
    # The user's own choice; the repertoire plays it instead of the recommended move.
    chosen: NamedMove | None
    # Of the move that the repertoire plays.
    loss: float
    # The chosen move loses more than a recommended move may.
    warning: bool
    # The frequently played moves.
    candidates: tuple[CandidateMove, ...]


class Mistake(_Record):
    """A frequent move of the opponent that loses much."""

    # The position in which the mistake can be played.
    ply: int
    move: LineMove
    share: float
    games: int
    loss: float
    # The user has only one good reply.
    only_move: bool
    # The engine's line against the mistake, from the position after it.
    punishment: tuple[LineMove, ...]


class Variant(_Record):
    # Follows from the name, so that it survives a rebuild.
    id: str
    name: str
    share: float
    low_data: bool
    # The main line; its last position is the target position.
    moves: tuple[LineMove, ...]
    own_positions: tuple[OwnPosition, ...]
    mistakes: tuple[Mistake, ...]


class Repertoire(_Record):
    opening_id: str
    color: Literal["white", "black"]
    # From the initial position to the starting position of the main lines.
    opening_moves: tuple[LineMove, ...]
    start_fen: str
    # There are fewer variants when the explorer data hold fewer groups.
    requested_variants: int
    # The share of all variants together.
    coverage: float
    variants: tuple[Variant, ...]


def named_move(board: chess.Board, move: chess.Move) -> NamedMove:
    return NamedMove(uci=move.uci(), san=board.san(move))


def line_moves(start: chess.Board, moves: Iterable[chess.Move]) -> tuple[LineMove, ...]:
    """Describe `moves`, played one after another from `start`."""
    board = start.copy(stack=False)
    described = []
    for move in moves:
        san = board.san_and_push(move)
        described.append(LineMove(uci=move.uci(), san=san, fen=board.fen()))
    return tuple(described)


def without_history(board: chess.Board) -> chess.Board:
    """The position alone, the same for every move order that reaches it."""
    return chess.Board(f"{board.epd()} 0 1")

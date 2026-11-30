"""A repertoire: the variants built for an opening, with everything shown about them.

Positions are FEN, moves carry UCI and SAN. A `ply` counts the moves of a main
line played before a position, so 0 is the starting position of the opening.
"""

from dataclasses import dataclass
from typing import Literal

import chess
from pydantic import BaseModel, ConfigDict

from chess_analysis.notation import LineMove, NamedMove


class _Record(BaseModel):
    model_config = ConfigDict(frozen=True)


@dataclass(frozen=True)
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
    # The user's own games added the variant to those selected from the explorer. A
    # repertoire saved before games could do that has no such mark.
    from_own_games: bool = False
    # The main line; its last position is the target position.
    moves: tuple[LineMove, ...]
    own_positions: tuple[OwnPosition, ...]
    mistakes: tuple[Mistake, ...]
    # Claude's explanation of the main line as plain text. It is kept apart from the
    # repertoire, so building leaves it empty.
    explanation: str | None = None


class AssessedChoice(_Record):
    """What a saved choice of the user loses, wherever its position lies."""

    # The first four fields of the FEN.
    position: str
    # In UCI.
    move: str
    loss: float
    # The move loses more than a recommended move may.
    warning: bool


class Repertoire(_Record):
    opening_id: str
    color: Literal["white", "black"]
    # From the initial position to the starting position of the main lines.
    opening_moves: tuple[LineMove, ...]
    start_fen: str
    # How many variants are asked of the explorer; its data may hold fewer groups, and
    # the user's own games can add variants.
    requested_variants: int
    # The share of all variants together.
    coverage: float
    variants: tuple[Variant, ...]
    # Every choice that the build read; none in a repertoire saved before they were assessed.
    assessed_choices: tuple[AssessedChoice, ...] = ()

    def find_variant(self, variant_id: str) -> Variant | None:
        return next((variant for variant in self.variants if variant.id == variant_id), None)


def without_history(board: chess.Board) -> chess.Board:
    """The position alone, the same for every move order that reaches it."""
    return chess.Board(f"{board.epd()} 0 1")

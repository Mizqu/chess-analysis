"""Read the moves of a game: a collected one from its PGN, or a list in SAN."""

import io
from collections.abc import Sequence
from dataclasses import dataclass

import chess
import chess.pgn

# A game that ended sooner was broken off: there is nothing to analyse.
_SHORTEST_ANALYSED_GAME = 2


class UnreadableGame(ValueError):
    """The record of a game cannot be read to its end; the message is written for the user."""


@dataclass(frozen=True)
class PlayedMove:
    move: chess.Move
    # The seconds on the mover's clock after the move; None when the record has none.
    clock: float | None


@dataclass(frozen=True)
class GameRecord:
    # From the initial position, as far as the record can be read.
    moves: tuple[PlayedMove, ...]
    # Whether the record was read to its end.
    complete: bool

    @property
    def too_short_to_analyse(self) -> bool:
        return self.complete and len(self.moves) < _SHORTEST_ANALYSED_GAME

    def require_complete(self) -> None:
        """Raise `UnreadableGame` unless the record was read to its end."""
        if not self.complete:
            raise UnreadableGame(
                f"Nie można odczytać zapisu partii po półruchu {len(self.moves)}."
            )


class _QuietBuilder(chess.pgn.GameBuilder):
    """Collects the errors of a record without logging them: the log would name the players."""

    def handle_error(self, error: Exception) -> None:
        self.game.errors.append(error)


def read_game(pgn: str) -> GameRecord:
    """The main line of a game that starts from the initial position."""
    game = chess.pgn.read_game(io.StringIO(pgn), Visitor=_QuietBuilder)
    if game is None:
        return GameRecord(moves=(), complete=True)
    moves = tuple(PlayedMove(node.move, node.clock()) for node in game.mainline())
    return GameRecord(moves=moves, complete=not game.errors)


def read_san_moves(moves: Sequence[str]) -> tuple[chess.Move, ...]:
    """Moves in SAN, played from the initial position.

    Raises `ValueError` for one that is not legal; the message names its ply, not the move.
    """
    board = chess.Board()
    for ply, san in enumerate(moves, start=1):
        try:
            move = board.parse_san(san)
        except ValueError:
            move = chess.Move.null()
        # A null move ("--") parses, but it is not a move of a game.
        if not move:
            raise ValueError(f"nielegalny ruch (półruch {ply})")
        board.push(move)
    return tuple(board.move_stack)


def same_moves(first: str, second: str) -> bool:
    """Whether two records give the same moves; one that cannot be read to its end gives none."""
    if first == second:
        return True
    one, other = read_game(first), read_game(second)
    return (
        one.complete
        and other.complete
        and [played.move for played in one.moves] == [played.move for played in other.moves]
    )

"""The game that the user is playing now, as far as its moves are known (game preparation
specification 4.2, 5.4).

It is held in memory alone, at most one game, and no route reports it (2.1). Neither its
moves nor its number are logged or named in an error.
"""

import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import chess

from chess_analysis.game_analysis.game_moves import read_san_moves

# A game without a report for so long was abandoned; it is not on (5.4).
ABANDONED_AFTER_SECONDS = 15 * 60
_MOST_PLIES = 600


@dataclass(frozen=True, eq=False)
class ReportedGame:
    """One report of a game: what it said, and when."""

    number: int
    # From the initial position.
    moves: tuple[chess.Move, ...]
    reported_at: float


class GameInProgress:
    """Safe to share between threads.

    `monotonic` gives the seconds by which the age of a report is told. A timer drops an
    abandoned game also when nothing asks for it.

    `on_change` is told of every game that comes to be held, and None when none is held
    any more, in the order of the changes. It is called while the state is locked, so it
    returns at once and asks nothing of this object.
    """

    def __init__(
        self,
        monotonic: Callable[[], float],
        on_change: Callable[[ReportedGame | None], None],
    ) -> None:
        self._monotonic = monotonic
        self._on_change = on_change
        self._lock = threading.Lock()
        self._game: ReportedGame | None = None
        self._abandonment: threading.Timer | None = None

    def report(self, number: int, san_moves: Sequence[str]) -> None:
        """Hold the game `number` with these moves in place of what was held.

        Raises `ValueError`, and holds what it held, for more than 600 plies and for a
        move that is not legal.
        """
        if len(san_moves) > _MOST_PLIES:
            raise ValueError(f"więcej niż {_MOST_PLIES} półruchów")
        moves = read_san_moves(san_moves)
        with self._lock:
            self._hold(ReportedGame(number, moves, self._monotonic()))

    def current(self) -> ReportedGame | None:
        """The game that is on; None when there is none."""
        with self._lock:
            game = self._game
            if game and self._monotonic() - game.reported_at >= ABANDONED_AFTER_SECONDS:
                self._hold(None)
            return self._game

    def end(self, number: int) -> None:
        """The game `number` is over; another game that is held stays."""
        with self._lock:
            if self._game is not None and self._game.number == number:
                self._hold(None)

    def close(self) -> None:
        with self._lock:
            self._hold(None)

    def _hold(self, game: ReportedGame | None) -> None:
        # Only while the lock is held.
        if self._abandonment is not None:
            self._abandonment.cancel()
        self._game, self._abandonment = game, None
        if game is not None:
            self._abandonment = threading.Timer(ABANDONED_AFTER_SECONDS, self._abandon, (game,))
            self._abandonment.daemon = True
            self._abandonment.start()
        self._on_change(game)

    def _abandon(self, game: ReportedGame) -> None:
        with self._lock:
            # A later report may have come while this one waited for the lock.
            if self._game is game:
                self._hold(None)

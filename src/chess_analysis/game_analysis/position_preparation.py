"""Analyse the positions of a list of moves in the background, ahead of the analysis of
the game that they are of (game preparation specification 4.3).

The results go to the engine's cache alone: nothing here reads, reports or announces
them (2.1). Neither the moves nor the positions are logged.
"""

import logging
import threading
import traceback
from collections.abc import Sequence
from dataclasses import dataclass

import chess

from chess_analysis.engine import Abandonment, AnalysisAbandoned, EngineError
from chess_analysis.game_analysis.analyser import GameAnalyser
from chess_analysis.game_analysis.game_moves import SHORTEST_ANALYSED_GAME

_THREAD_NAME = "position-preparation"
# How long a stop waits for the preparation to end.
_STOP_TIMEOUT_SECONDS = 5

_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class _Preparation:
    """The list whose positions are being analysed."""

    moves: tuple[chess.Move, ...]
    abandonment: Abandonment


class PositionPreparation:
    """Prepares one list of moves at a time, the latest one asked for.

    Safe to share between threads. Close it before the engine of its analyser.
    """

    def __init__(self, analyser: GameAnalyser) -> None:
        self._analyser = analyser
        # Guards everything below and wakes the thread.
        self._changed = threading.Condition()
        # The list that is to be prepared next.
        self._waiting: tuple[chess.Move, ...] | None = None
        self._running: _Preparation | None = None
        self._thread: threading.Thread | None = None
        self._closed = False

    def prepare(self, moves: Sequence[chess.Move]) -> None:
        """Prepare the positions of `moves`, played from the initial one, in place of what
        was asked for before; returns at once.

        The preparation under way goes on when `moves` begin with its list, so that the
        next move of a game does not lose the search that runs. Otherwise it ends. A list
        too short to be a game that is analysed, also the empty one, asks for nothing.
        """
        moves = tuple(moves)
        with self._changed:
            if self._closed:
                return
            running = self._running
            if running is not None and moves[: len(running.moves)] != running.moves:
                running.abandonment.abandon()
            self._waiting = moves if len(moves) >= SHORTEST_ANALYSED_GAME else None
            if self._waiting is not None and self._thread is None:
                self._thread = threading.Thread(target=self._work, name=_THREAD_NAME, daemon=True)
                self._thread.start()
            self._changed.notify_all()

    def close(self) -> None:
        """End the preparation under way and start no other."""
        with self._changed:
            self._closed = True
            if self._running is not None:
                self._running.abandonment.abandon()
            self._changed.notify_all()
        if self._thread is not None:
            self._thread.join(_STOP_TIMEOUT_SECONDS)

    def _work(self) -> None:
        while (preparation := self._next()) is not None:
            try:
                self._analyser.analyse_positions(preparation.moves, preparation.abandonment)
            except AnalysisAbandoned:
                pass
            # Only the classes of the errors, not the messages, which could name a
            # position. The next list is tried.
            except (EngineError, OSError) as error:
                _log.warning(
                    "Nie przygotowano pozycji partii w toku (%d półruchów): %s",
                    len(preparation.moves),
                    _cause_classes(error),
                )
            except Exception as error:
                _log.error(
                    "Przygotowanie pozycji partii w toku nie powiodło się (%s)\n%s",
                    type(error).__name__,
                    "".join(traceback.format_tb(error.__traceback__)),
                )

    def _next(self) -> _Preparation | None:
        """Wait for a list to prepare; None once closed."""
        with self._changed:
            self._running = None
            self._changed.wait_for(lambda: self._closed or self._waiting is not None)
            if self._closed:
                return None
            self._running = _Preparation(self._waiting, Abandonment())
            self._waiting = None
            return self._running


def _cause_classes(error: BaseException) -> str:
    """The class of `error` and of every error it was raised from, as `A <- B`."""
    classes = []
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        classes.append(type(error).__name__)
        error = error.__cause__
    return " <- ".join(classes)

"""Analyse the position on display, deeper and deeper, on a Stockfish process of its own.

One position is analysed at a time and the latest request wins: it stops the search
that runs and ends the request before it, which gets none of the later results. The
deepest result of each position and number of lines is remembered until the
application stops and shown at once when the position is asked for again. Nothing
is stored on disk.
"""

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Literal

import chess
import chess.engine

from chess_analysis.config import EngineConfig
from chess_analysis.engine import (
    PROCESS_FAILURES,
    Abandonment,
    EngineError,
    EngineProcess,
    Line,
    end_search,
    evaluated_position,
    line_from_info,
    require_possible,
)

_log = logging.getLogger(__name__)

_THREAD_NAME = "live-analysis"
_THREAD_END_TIMEOUT_SECONDS = 5

# Why a search is over: it reached its depth, no move is legal in its position, a
# later request took its place, its reader left, or the engine failed.
Ending = Literal["completed", "game_over", "superseded", "abandoned", "failed"]


@dataclass(frozen=True)
class DepthAnalysis:
    """The lines of a position, best first, all searched to the same depth."""

    depth: int
    lines: tuple[Line, ...]


@dataclass(frozen=True)
class LiveState:
    # The deepest result so far; none before the first one.
    analysis: DepthAnalysis | None = None
    # None while the search may still deepen.
    ending: Ending | None = None
    # The result of the game, as in PGN, when the ending is "game_over".
    result: str | None = None
    # Why the engine failed, written for the user, when the ending is "failed".
    error: str | None = None


class LiveSearch:
    """One request for the analysis of a position. Safe to share between threads.

    Its state changes until it has an ending, and `notify` is called after each
    change, from whichever thread made it.
    """

    def __init__(
        self,
        board: chess.Board,
        lines: int,
        depth: int | None,
        remembered: DepthAnalysis | None,
        notify: Callable[[], None],
    ) -> None:
        self.board = board
        # No more than the position has legal moves.
        self.lines = lines
        # None searches until the search is stopped.
        self.depth = depth
        # Stops the engine's search of this request, once it is over.
        self.abandonment = Abandonment()
        self._notify = notify
        self._lock = threading.Lock()
        self._state = LiveState(analysis=remembered)

    def state(self) -> LiveState:
        with self._lock:
            return self._state

    def abandon(self) -> None:
        """Nobody reads the results any more."""
        self.end("abandoned")

    def show(self, analysis: DepthAnalysis) -> None:
        """Take a result of the engine; one that is not deeper than the shown one is not."""
        with self._lock:
            shown = self._state.analysis
            if self._state.ending is not None or (
                shown is not None and analysis.depth <= shown.depth
            ):
                return
            self._state = replace(self._state, analysis=analysis)
        self._notify()

    def end(self, ending: Ending, *, result: str | None = None, error: str | None = None) -> None:
        """Give the search its ending, unless it has one, and stop the engine."""
        with self._lock:
            if self._state.ending is not None:
                return
            self._state = replace(self._state, ending=ending, result=result, error=error)
        self.abandonment.abandon()
        self._notify()


class LiveAnalysis:
    """The live process of Stockfish and the one search that it serves.

    The process starts with the first search and starts again after a failure.
    `close` ends it. Safe to share between threads; `start` does not wait for the
    engine.
    """

    def __init__(self, settings: EngineConfig) -> None:
        self._process = EngineProcess(settings.path, settings.live)
        # Guards everything below and wakes the thread that searches.
        self._changed = threading.Condition()
        self._current: LiveSearch | None = None
        # The current search while the thread has not taken it yet.
        self._next: LiveSearch | None = None
        self._thread: threading.Thread | None = None
        self._closed = False
        # By position and number of lines.
        self._remembered: dict[tuple[str, int], DepthAnalysis] = {}

    def start(
        self,
        board: chess.Board,
        *,
        lines: int,
        depth: int | None,
        notify: Callable[[], None],
    ) -> LiveSearch:
        """Analyse `board` in place of whatever is analysed now.

        `board` carries the moves that led to it, so that the engine sees
        repetitions. The search ends at `depth`, or only when it is stopped.
        """
        require_possible(board)
        count = min(lines, board.legal_moves.count())
        with self._changed:
            previous = self._current
            remembered = self._remembered.get((evaluated_position(board), count))
            search = LiveSearch(board.copy(), count, depth, remembered, notify)
            self._current = search
            self._next = None
            if self._closed:
                search.end("failed", error="Silnik jest zamknięty.")
            elif count == 0:
                search.end("game_over", result=board.result())
            else:
                self._next = search
                if self._thread is None:
                    self._thread = threading.Thread(
                        target=self._work, name=_THREAD_NAME, daemon=True
                    )
                    self._thread.start()
                self._changed.notify_all()
        if previous is not None:
            previous.end("superseded")
        return search

    def close(self) -> None:
        """End the search, the process and the thread; no new ones start."""
        with self._changed:
            self._closed = True
            current, self._current = self._current, None
            self._next = None
            thread = self._thread
            self._changed.notify_all()
        if current is not None:
            current.end("failed", error="Silnik jest zamknięty.")
        self._process.close()
        if thread is not None:
            thread.join(_THREAD_END_TIMEOUT_SECONDS)

    def _work(self) -> None:
        while True:
            with self._changed:
                self._changed.wait_for(lambda: self._closed or self._next is not None)
                if self._closed:
                    return
                search, self._next = self._next, None
            self._search(search)

    def _search(self, search: LiveSearch) -> None:
        """Run the engine until it reaches the depth of `search` or `search` is over."""
        if search.state().ending is not None:
            return
        process = None
        try:
            process = self._process.running()
            limit = None if search.depth is None else chess.engine.Limit(depth=search.depth)
            found = process.analysis(search.board, limit, multipv=search.lines)
            report = _Report(search.lines)
            with search.abandonment.stopping(lambda: end_search(found)):
                # Read to the end also when stopped: only then is the engine free.
                for info in found:
                    analysis = report.add(info)
                    if analysis is not None:
                        self._record(search, analysis)
        except EngineError as error:
            search.end("failed", error=str(error))
        except PROCESS_FAILURES as error:
            self._process.discard(process)
            search.end("failed", error=f"Silnik przerwał analizę: {error!r}")
        except Exception as error:
            # The thread has to survive for the next request.
            _log.exception("Analiza na żywo nie powiodła się")
            if process is not None:
                self._process.discard(process)
            search.end(
                "failed",
                error=f"Analiza nie powiodła się z powodu błędu programu "
                f"({type(error).__name__}). Szczegóły są w logu.",
            )
        else:
            search.end("completed")

    def _record(self, search: LiveSearch, analysis: DepthAnalysis) -> None:
        with self._changed:
            # A result that arrives after the search is over is not used at all.
            if search is not self._current or search.state().ending is not None:
                return
            key = (evaluated_position(search.board), search.lines)
            remembered = self._remembered.get(key)
            if remembered is None or analysis.depth >= remembered.depth:
                self._remembered[key] = analysis
        search.show(analysis)


class _Report:
    """Puts together the lines that the engine sends one by one.

    A result is a report of every line, in order, with exact scores of one depth.
    While it searches, the engine also reports lines of two depths and scores that
    are only bounds.
    """

    def __init__(self, lines: int) -> None:
        self._count = lines
        self._lines: list[chess.engine.InfoDict] = []

    def add(self, info: chess.engine.InfoDict) -> DepthAnalysis | None:
        """The result that `info` completes, if it does."""
        if "depth" not in info or "score" not in info or not info.get("pv"):
            return None
        number = info.get("multipv", 1)
        if number == 1:
            self._lines = []
        follows = number == len(self._lines) + 1 and (
            not self._lines or info["depth"] == self._lines[0]["depth"]
        )
        if not follows or info.get("lowerbound") or info.get("upperbound"):
            self._lines = []
            return None
        self._lines.append(info)
        if len(self._lines) < self._count:
            return None
        lines, self._lines = self._lines, []
        return DepthAnalysis(lines[0]["depth"], tuple(line_from_info(line) for line in lines))

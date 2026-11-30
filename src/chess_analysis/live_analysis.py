"""Analyse the position on display, deeper and deeper, on a Stockfish process of its own.

One position is analysed at a time and the latest request wins: it stops the search
that runs and ends the request before it, which gets none of the later results. The
deepest result of each position and number of lines is remembered until the
application stops and shown at once when the position is asked for again. Nothing
is stored on disk.

A request can ask for what comparing the position with the one before its last move
takes. That earlier position is then analysed first, as deep as asked, unless such
a result of it is remembered, and the shown position is searched at least as deep.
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
    # The result to show: the remembered one, then each deeper one within the
    # requested depth; none before the first one.
    analysis: DepthAnalysis | None = None
    # The deepest result, which a comparison can take beyond the requested depth.
    deepest: DepthAnalysis | None = None
    # Of the position before the last move, once there is one as deep as the
    # comparison asks for.
    previous: DepthAnalysis | None = None
    # Of the position two moves back, when a result that deep was remembered at the
    # time of the request.
    two_back: DepthAnalysis | None = None
    # None while the search may still deepen.
    ending: Ending | None = None
    # The result of the game, as in PGN, when the ending is "game_over".
    result: str | None = None
    # Why the engine failed, written for the user, when the ending is "failed".
    error: str | None = None
    # A later request came, whether or not the search was over by then.
    overtaken: bool = False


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
        comparison_depth: int | None,
        state: LiveState,
        notify: Callable[[], None],
    ) -> None:
        self.board = board
        # No more than the position has legal moves.
        self.lines = lines
        # None searches until the search is stopped.
        self.depth = depth
        # How deep the position and the one before it are analysed to be compared;
        # None when they are not.
        self.comparison_depth = comparison_depth
        # Stops the engine's search of this request, once it is over.
        self.abandonment = Abandonment()
        self._notify = notify
        self._lock = threading.Lock()
        self._state = state

    def state(self) -> LiveState:
        with self._lock:
            return self._state

    def abandon(self) -> None:
        """Nobody reads the results any more."""
        self.end("abandoned")

    def show(self, analysis: DepthAnalysis) -> None:
        """Take a result of the engine for the position.

        It is shown when it is deeper than the shown one and not beyond the requested
        depth.
        """
        with self._lock:
            state = self._state
            if state.ending is not None or not _deeper(analysis, state.deepest):
                return
            wanted = self.depth is None or analysis.depth <= self.depth
            shown = analysis if wanted and _deeper(analysis, state.analysis) else state.analysis
            self._state = replace(state, analysis=shown, deepest=analysis)
        self._notify()

    def compare_with(self, previous: DepthAnalysis) -> None:
        """Take the analysis of the position before the last move."""
        with self._lock:
            if self._state.ending is not None:
                return
            self._state = replace(self._state, previous=previous)
        self._notify()

    def overtake(self) -> None:
        """A later request takes the place of this one, which ends it if it still runs."""
        with self._lock:
            ending = self._state.ending or "superseded"
            self._state = replace(self._state, ending=ending, overtaken=True)
        self.abandonment.abandon()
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
        # By position and then by number of lines.
        self._remembered: dict[str, dict[int, DepthAnalysis]] = {}

    def start(
        self,
        board: chess.Board,
        *,
        lines: int,
        depth: int | None,
        notify: Callable[[], None],
        comparison_depth: int | None = None,
    ) -> LiveSearch:
        """Analyse `board` in place of whatever is analysed now.

        `board` carries the moves that led to it, so that the engine sees
        repetitions. The search ends at `depth`, or only when it is stopped.

        With `comparison_depth`, and a board that a move led to, the search also
        gives the analysis of the position before that move, that deep, and goes at
        least that deep itself, also beyond `depth`, without showing those results.
        """
        require_possible(board)
        count = min(lines, board.legal_moves.count())
        compared = comparison_depth if board.move_stack else None
        with self._changed:
            earlier = self._current
            remembered = self._remembered.get(evaluated_position(board), {}).get(count)
            state = LiveState(analysis=remembered, deepest=remembered)
            if compared is not None:
                state = replace(
                    state,
                    previous=self._remembered_before(board, 1, compared),
                    two_back=self._remembered_before(board, 2, compared),
                )
            search = LiveSearch(board.copy(), count, depth, compared, state, notify)
            self._current = search
            self._next = None
            if self._closed:
                search.end("failed", error="Silnik jest zamknięty.")
            elif count == 0 and (compared is None or state.previous is not None):
                search.end("game_over", result=board.result())
            else:
                self._next = search
                if self._thread is None:
                    self._thread = threading.Thread(
                        target=self._work, name=_THREAD_NAME, daemon=True
                    )
                    self._thread.start()
                self._changed.notify_all()
        if earlier is not None:
            earlier.overtake()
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
        """Run the engine until it reaches the depths of `search` or `search` is over."""
        if search.state().ending is not None:
            return
        process = None
        try:
            process = self._process.running()
            if search.comparison_depth is not None and search.state().previous is None:
                self._analyse_previous(process, search)
            if search.lines == 0:
                search.end("game_over", result=search.board.result())
            elif search.state().ending is None:
                depth = search.depth
                if depth is not None and search.comparison_depth is not None:
                    depth = max(depth, search.comparison_depth)
                self._run(process, search, search.board, search.lines, depth, search.show)
        except EngineError as error:
            self._fail(search, str(error))
        except PROCESS_FAILURES as error:
            self._process.discard(process)
            self._fail(search, f"Silnik przerwał analizę: {error!r}")
        except Exception as error:
            # The thread has to survive for the next request.
            _log.exception("Analiza na żywo nie powiodła się")
            if process is not None:
                self._process.discard(process)
            self._fail(
                search,
                f"Analiza nie powiodła się z powodu błędu programu "
                f"({type(error).__name__}). Szczegóły są w logu.",
            )
        else:
            search.end("completed")

    def _analyse_previous(
        self, process: chess.engine.SimpleEngine, search: LiveSearch
    ) -> None:
        """Analyse the position before the last move of `search`, as deep as it asks."""
        board = _moves_back(search.board, 1)
        # One line: only the best one is compared, and it is found the soonest.
        self._run(process, search, board, 1, search.comparison_depth, lambda _: None)
        with self._changed:
            found = self._remembered_before(search.board, 1, search.comparison_depth)
        if found is not None:
            search.compare_with(found)

    def _run(
        self,
        process: chess.engine.SimpleEngine,
        search: LiveSearch,
        board: chess.Board,
        lines: int,
        depth: int | None,
        take: Callable[[DepthAnalysis], None],
    ) -> None:
        """One search of the engine for `search`; `take` receives the results of `board`."""
        limit = None if depth is None else chess.engine.Limit(depth=depth)
        found = process.analysis(board, limit, multipv=lines)
        report = _Report(lines)
        with search.abandonment.stopping(lambda: end_search(found)):
            # Read to the end also when stopped: only then is the engine free.
            for info in found:
                analysis = report.add(info)
                if analysis is not None and self._remember(search, board, lines, analysis):
                    take(analysis)

    def _fail(self, search: LiveSearch, message: str) -> None:
        if search.lines == 0:
            # Only the position before the end of the game was analysed: the result stands.
            _log.warning("Nie oceniono ruchu kończącego partię: %s", message)
            search.end("game_over", result=search.board.result())
        else:
            search.end("failed", error=message)

    def _remember(
        self, search: LiveSearch, board: chess.Board, lines: int, analysis: DepthAnalysis
    ) -> bool:
        """Remember a result that came while `search` runs; False for any other."""
        with self._changed:
            # A result that arrives after the search is over is not used at all.
            if search is not self._current or search.state().ending is not None:
                return False
            results = self._remembered.setdefault(evaluated_position(board), {})
            if lines not in results or analysis.depth >= results[lines].depth:
                results[lines] = analysis
        return True

    def _remembered_before(
        self, board: chess.Board, moves: int, depth: int
    ) -> DepthAnalysis | None:
        """The deepest remembered result, of any number of lines, `moves` moves back.

        None when `board` has not that many moves or no result is `depth` deep. The
        caller holds `_changed`.
        """
        if len(board.move_stack) < moves:
            return None
        results = self._remembered.get(evaluated_position(_moves_back(board, moves)), {})
        found = max(results.values(), key=lambda result: result.depth, default=None)
        return found if found is not None and found.depth >= depth else None


def _moves_back(board: chess.Board, moves: int) -> chess.Board:
    """The position `moves` moves before that of `board`, with the moves that led to it."""
    earlier = board.copy()
    for _ in range(moves):
        earlier.pop()
    return earlier


def _deeper(analysis: DepthAnalysis, other: DepthAnalysis | None) -> bool:
    return other is None or analysis.depth > other.depth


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

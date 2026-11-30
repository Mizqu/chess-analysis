"""Analyse the position on display, deeper and deeper, on a Stockfish process of its own.

One position is analysed at a time and the latest request wins: it stops the search
that runs and ends the request before it, which gets none of the later results. The
deepest result of each position and number of lines is remembered until the
application stops and shown at once when the position is asked for again. Nothing
is stored on disk.

A request can ask for what comparing the position with the one before its last move
takes. That earlier position is then analysed first, as deep as asked, unless such
a result of it is remembered, and the shown position is searched at least as deep.
The comparison may also turn out to need the earlier position with two lines
(position games specification 4.8.4). The search of the shown position then stops
for that analysis and starts again after it, unless it has reached its depth.
"""

import contextlib
import logging
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from typing import Literal, Protocol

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
# Of the analysis that tells how much better the best move is than the second one.
_SECOND_LINES = 2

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
    # Of the position before the last move with at least two lines, once there is
    # one as deep as the comparison asks for.
    previous_two_lines: DepthAnalysis | None = None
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


class Comparison(Protocol):
    """What comparing the position of a search with the one before its last move
    takes. Safe to share between threads.
    """

    # How deep the position and the one before it are analysed.
    depth: int

    def needs_second_line(self, state: LiveState) -> bool | None:
        """Whether the comparison needs the earlier position with two lines too, as
        far as `state` of the search tells. None while that also depends on something
        that `subscribe` tells of.
        """

    def subscribe(self, listener: Callable[[], None]) -> None:
        """Call `listener`, from any thread, when `needs_second_line` may answer
        otherwise although the state is the same.
        """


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
        comparison: Comparison | None,
        state: LiveState,
        notify: Callable[[], None],
    ) -> None:
        self.board = board
        # No more than the position has legal moves.
        self.lines = lines
        # None searches until the search is stopped.
        self.depth = depth
        # None when the position is not compared with the one before its last move.
        self.comparison = comparison
        # Stops the engine's search of this request, once it is over.
        self.abandonment = Abandonment()
        # Set when the comparison may have learnt whether it needs the second line.
        self.reconsidered = threading.Event()
        self._notify = notify
        self._lock = threading.Lock()
        self._state = state
        # Whether the position before the last move has been searched with two lines.
        self._second_line_searched = False
        # Stops the engine's search of the shown position, while one runs.
        self._pause: Callable[[], None] | None = None
        # The ending, with the result of the game, that the search has when a later
        # request takes its place after the shown position needs no further search.
        self._reached: tuple[Ending, str | None] | None = None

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
        self._take(previous=previous)

    def compare_with_two_lines(self, previous: DepthAnalysis) -> None:
        """Take the analysis with two lines of the position before the last move."""
        self._take(previous_two_lines=previous)

    def second_line_wanted(self) -> bool | None:
        """Whether the position before the last move is to be searched with two lines
        now; None while the comparison cannot tell yet.
        """
        state = self.state()
        if (
            self.comparison is None
            or self._second_line_searched
            or state.ending is not None
            or state.previous_two_lines is not None
        ):
            return False
        return self.comparison.needs_second_line(state)

    def start_second_line(self) -> None:
        """The search with two lines begins; it is not repeated, whatever it finds."""
        self._second_line_searched = True

    @contextlib.contextmanager
    def pausing(self, stop: Callable[[], None]) -> Iterator[None]:
        """Call `stop`, which ends the search of the shown position, when the second
        line is wanted inside the block.
        """
        with self._lock:
            self._pause = stop
        try:
            self.pause_if_second_line_wanted()
            yield
        finally:
            with self._lock:
                self._pause = None

    def pause_if_second_line_wanted(self) -> None:
        if self.second_line_wanted():
            with self._lock:
                stop = self._pause
            if stop is not None:
                stop()

    def reconsider(self) -> None:
        """The comparison may now tell whether it needs the second line."""
        self.pause_if_second_line_wanted()
        self.reconsidered.set()

    def wait_to_be_reconsidered(self) -> None:
        """Return after `reconsider`, and once the search is over."""
        with self.abandonment.stopping(self.reconsidered.set):
            self.reconsidered.wait()

    def reach(self, ending: Ending, result: str | None = None) -> None:
        """The shown position needs no further search: the search keeps `ending` and
        `result` also when a later request comes before it is over.
        """
        with self._lock:
            self._reached = ending, result

    def overtake(self) -> None:
        """A later request takes the place of this one, which ends it if it still runs."""
        with self._lock:
            if self._state.ending is None:
                ending, result = self._reached or ("superseded", None)
                self._state = replace(self._state, ending=ending, result=result)
            self._state = replace(self._state, overtaken=True)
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

    def _take(self, **found: DepthAnalysis) -> None:
        with self._lock:
            if self._state.ending is not None:
                return
            self._state = replace(self._state, **found)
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
        comparison: Comparison | None = None,
    ) -> LiveSearch:
        """Analyse `board` in place of whatever is analysed now.

        `board` carries the moves that led to it, so that the engine sees
        repetitions. The search ends at `depth`, or only when it is stopped.

        With `comparison`, and a board that a move led to, the search also gives the
        analysis of the position before that move, as deep as the comparison asks,
        and with two lines when it turns out to need them. It goes at least that deep
        itself, also beyond `depth`, without showing those results.
        """
        require_possible(board)
        count = min(lines, board.legal_moves.count())
        compared = comparison if board.move_stack else None
        with self._changed:
            earlier = self._current
            remembered = self._remembered.get(evaluated_position(board), {}).get(count)
            state = LiveState(analysis=remembered, deepest=remembered)
            if compared is not None:
                state = replace(
                    state,
                    previous=self._remembered_before(board, 1, compared.depth),
                    previous_two_lines=self._remembered_before(
                        board, 1, compared.depth, _SECOND_LINES
                    ),
                    two_back=self._remembered_before(board, 2, compared.depth),
                )
            search = LiveSearch(board.copy(), count, depth, compared, state, notify)
            if compared is not None:
                # Before the thread asks for the first time, so that nothing is missed.
                compared.subscribe(search.reconsider)
            self._current = search
            self._next = None
            if self._closed:
                search.end("failed", error="Silnik jest zamknięty.")
            elif count == 0 and (
                compared is None
                or (state.previous is not None and search.second_line_wanted() is False)
            ):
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
        """Run the engine until `search` has what it asks for or is over."""
        if search.state().ending is not None:
            return
        process = None
        try:
            process = self._process.running()
            if search.comparison is not None and search.state().previous is None:
                self._analyse_previous(process, search)
            self._follow(process, search)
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
            if search.lines == 0:
                search.end("game_over", result=search.board.result())
            else:
                search.end("completed")

    def _follow(self, process: chess.engine.SimpleEngine, search: LiveSearch) -> None:
        """Search the shown position, and the one before it with two lines when the
        comparison turns out to need that, until nothing is left to search or to
        learn.
        """
        searched = search.lines == 0
        if searched:
            search.reach("game_over", search.board.result())
        while search.state().ending is None:
            # Cleared first, so that nothing learnt during the question is missed.
            search.reconsidered.clear()
            wanted = search.second_line_wanted()
            if wanted:
                self._analyse_second_line(process, search)
            elif not searched:
                searched = self._search_shown(process, search)
                if searched:
                    search.reach("completed")
            elif wanted is None:
                search.wait_to_be_reconsidered()
            else:
                return

    def _search_shown(self, process: chess.engine.SimpleEngine, search: LiveSearch) -> bool:
        """Search the shown position; False when the search stopped for the second
        line and is to start again after it.
        """
        depth = search.depth
        if depth is not None and search.comparison is not None:
            depth = max(depth, search.comparison.depth)

        def take(analysis: DepthAnalysis) -> None:
            search.show(analysis)
            search.pause_if_second_line_wanted()

        self._run(process, search, search.board, search.lines, depth, take, search.pausing)
        deepest = search.state().deepest
        if depth is not None and deepest is not None and deepest.depth >= depth:
            return True
        return not search.second_line_wanted()

    def _analyse_previous(
        self, process: chess.engine.SimpleEngine, search: LiveSearch
    ) -> None:
        """Analyse the position before the last move of `search`, as deep as it asks."""
        # One line: only the best one is compared, and it is found the soonest.
        found = self._analyse_before(process, search, 1)
        if found is not None:
            search.compare_with(found)

    def _analyse_second_line(
        self, process: chess.engine.SimpleEngine, search: LiveSearch
    ) -> None:
        """Analyse that position with two lines, as deep."""
        search.start_second_line()
        found = self._analyse_before(process, search, _SECOND_LINES)
        if found is not None:
            search.compare_with_two_lines(found)

    def _analyse_before(
        self, process: chess.engine.SimpleEngine, search: LiveSearch, lines: int
    ) -> DepthAnalysis | None:
        """Search the position before the last move of `search` with `lines` lines, as
        deep as the comparison asks; none when the search ends short of that.
        """
        depth = search.comparison.depth
        board = _moves_back(search.board, 1)
        self._run(process, search, board, lines, depth, lambda _: None)
        with self._changed:
            return self._remembered_before(search.board, 1, depth, lines)

    def _run(
        self,
        process: chess.engine.SimpleEngine,
        search: LiveSearch,
        board: chess.Board,
        lines: int,
        depth: int | None,
        take: Callable[[DepthAnalysis], None],
        pausing: Callable[
            [Callable[[], None]], contextlib.AbstractContextManager[None]
        ] = contextlib.nullcontext,
    ) -> None:
        """One search of the engine for `search`; `take` receives the results of `board`.

        `pausing` is given what ends this search before it is over, for as long as
        the search runs.
        """
        limit = None if depth is None else chess.engine.Limit(depth=depth)
        found = process.analysis(board, limit, multipv=lines)
        report = _Report(lines)

        def stop() -> None:
            end_search(found)

        with search.abandonment.stopping(stop), pausing(stop):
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
        self, board: chess.Board, moves: int, depth: int, lines: int = 1
    ) -> DepthAnalysis | None:
        """The deepest remembered result, of `lines` lines or more, `moves` moves back.

        None when `board` has not that many moves or no such result is `depth` deep.
        The caller holds `_changed`.
        """
        if len(board.move_stack) < moves:
            return None
        results = self._remembered.get(evaluated_position(_moves_back(board, moves)), {})
        found = max(
            (result for count, result in results.items() if count >= lines),
            key=lambda result: result.depth,
            default=None,
        )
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

"""Analyse positions with Stockfish and keep the results on disk.

`Engine` is the background processes: every analysis but the one of the position on
display goes to one of them, whichever is free. `EngineProcess` is what it shares
with other users of Stockfish, each of which has a process of its own.

A result is stored under everything the engine is asked: the position without
its history and move number, the depth, the number of lines and, when the
analysis is limited to certain moves, those moves.

An analysis that nobody waits for any more can be abandoned: its search ends and
its unfinished result is not stored. One abandonment ends the searches of all its
analyses, which may run on several processes.

A deferrable analysis, one of many that nobody waits for in particular, lets every
other one search first. Whatever else yields in the same way, as the other work
of a game's analysis does, waits with `wait_while_holding_back`.
"""

import concurrent.futures
import contextlib
import hashlib
import json
import threading
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

import chess
import chess.engine

from chess_analysis.config import EngineConfig, EngineProcessConfig
from chess_analysis.json_files import write_json

_CACHE_DIRECTORY = Path("cache", "engine")
_CACHE_SCHEMA_VERSION = 1
_EXIT_TIMEOUT_SECONDS = 5
# How long the first search of a new process may take to start: the process sets up its
# threads and clears its hash memory first, which python-chess gives 10 seconds to.
START_TIMEOUT_SECONDS = 60
# How often an analysis that waits for its turn looks whether it still should.
_WAITING_CHECK_SECONDS = 0.05
# python-chess reports a dead process with its own errors or, when its event loop
# ends first, by cancelling the call. Starting the process can fail with OSError.
PROCESS_FAILURES = (chess.engine.EngineError, concurrent.futures.CancelledError, OSError)


class EngineError(Exception):
    """The engine could not analyse a position; a later call starts it again."""


class AnalysisAbandoned(Exception):
    """The caller gave the analysis up before it ended; nothing was stored."""


class Abandonment:
    """Lets any thread give up the analyses that nobody waits for any more."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._abandoned = False
        # End the searches that run for this abandonment now, one per process.
        self._stops: list[Callable[[], None]] = []
        self._derived: list[Abandonment] = []

    def abandon(self) -> None:
        with self._lock:
            self._abandoned = True
            stops = list(self._stops)
            derived = list(self._derived)
        for stop in stops:
            stop()
        for abandonment in derived:
            abandonment.abandon()

    def check(self) -> None:
        """Raise `AnalysisAbandoned` once the analysis has been given up."""
        with self._lock:
            if self._abandoned:
                raise AnalysisAbandoned("Analiza została porzucona.")

    def derive(self) -> "Abandonment":
        """An abandonment that this one abandons too, but that can also be abandoned alone."""
        derived = Abandonment()
        with self._lock:
            self._derived.append(derived)
            abandoned = self._abandoned
        if abandoned:
            derived.abandon()
        return derived

    @contextlib.contextmanager
    def stopping(self, stop: Callable[[], None]) -> Iterator[None]:
        """Call `stop` if the analysis is, or has been, abandoned inside the block.

        Blocks of several threads may be open at once.
        """
        with self._lock:
            self._stops.append(stop)
            abandoned = self._abandoned
        try:
            if abandoned:
                stop()
            yield
        finally:
            with self._lock:
                self._stops.remove(stop)


@dataclass(frozen=True)
class Line:
    """One variation and its evaluation, which carries White's point of view."""

    score: chess.engine.PovScore
    moves: tuple[chess.Move, ...]

    @property
    def move(self) -> chess.Move:
        """The move that the line evaluates."""
        return self.moves[0]


@dataclass(frozen=True)
class Analysis:
    """The lines for a position, best first; none when no move is legal."""

    lines: tuple[Line, ...]


class EngineProcess:
    """One Stockfish process with its own settings.

    It starts when it is first asked for and starts again after a failure.
    `close` ends it for good. Safe to share between threads.
    """

    def __init__(self, path: Path, settings: EngineProcessConfig) -> None:
        self._path = path
        self._settings = settings
        # Guards the process handle, which `close` takes while a search runs.
        self._handling = threading.Lock()
        self._process: chess.engine.SimpleEngine | None = None
        self._closed = False
        # What bounds the start of a search once the process is ready.
        self._searching_timeout: float | None = None

    def running(self) -> chess.engine.SimpleEngine:
        """The process, started now when there is none; raises `EngineError`."""
        with self._handling:
            self.require_open()
            if self._process is not None and self._process.returncode.done():
                # It died between two searches.
                self._process.close()
                self._process = None
            if self._process is None:
                self._process = self._start()
            return self._process

    def require_open(self) -> None:
        """Raise `EngineError` once the process has been closed."""
        if self._closed:
            raise EngineError("Silnik jest zamknięty.")

    def settled(self, process: chess.engine.SimpleEngine) -> None:
        """The first search of `process` has started: it is ready, so a search that does not
        start soon is a failure again."""
        process.timeout = self._searching_timeout

    def discard(self, process: chess.engine.SimpleEngine) -> None:
        """End `process`, which failed; the next use starts another one."""
        with self._handling:
            if self._process is process:
                self._process = None
        _stop(process)

    def close(self) -> None:
        """End the process, also in the middle of a search; no new one starts."""
        with self._handling:
            self._closed = True
            process, self._process = self._process, None
        if process is not None:
            _stop(process)

    def _start(self) -> chess.engine.SimpleEngine:
        path = self._path
        try:
            process = chess.engine.SimpleEngine.popen_uci(str(path))
        except PROCESS_FAILURES as error:
            raise EngineError(f"Nie można uruchomić silnika {path}: {error!r}") from error
        try:
            process.configure(
                {"Threads": self._settings.threads, "Hash": self._settings.hash_mb}
            )
        except PROCESS_FAILURES as error:
            _stop(process)
            raise EngineError(f"Silnik {path} odrzucił ustawienia: {error}") from error
        # The first search waits for the process to get ready, which a cold start with a
        # large hash can take longer than the library's limit. Waiting in a command of its
        # own (`ping`) would log every line that the process prints meanwhile, such as
        # "info string Using 4 threads", as unexpected output; the search reads them as info.
        self._searching_timeout = process.timeout
        process.timeout = START_TIMEOUT_SECONDS
        return process


class _Ticket:
    """One analysis that waits for a process and then searches on it."""

    def __init__(self, deferrable: bool) -> None:
        self.deferrable = deferrable
        self.queued = False


class _SearchTurns:
    """Who searches next: as many at a time as there are processes, a deferrable
    search only when no other wants to.
    """

    def __init__(self, processes: int) -> None:
        self._changed = threading.Condition()
        self._free = list(range(processes))
        # Searches that wait and are not deferrable.
        self._waiting = 0
        # Blocks inside which no deferrable search starts.
        self._holding_back = 0

    @contextlib.contextmanager
    def turn(self, ticket: _Ticket, check: Callable[[], None]) -> Iterator[int]:
        """The number of a free process for one search; `check` raises to give up the wait."""
        with self._changed:
            ticket.queued = True
            if not ticket.deferrable:
                self._waiting += 1
            try:
                while not self._free or (
                    ticket.deferrable and (self._waiting or self._holding_back)
                ):
                    self._changed.wait(_WAITING_CHECK_SECONDS)
                    check()
                # The first one, so that a process that is not needed does not start.
                process = self._free.pop(0)
            finally:
                ticket.queued = False
                if not ticket.deferrable:
                    self._waiting -= 1
                    self._changed.notify_all()
        try:
            check()
            yield process
        finally:
            with self._changed:
                self._free.append(process)
                self._free.sort()
                self._changed.notify_all()

    def upgrade(self, ticket: _Ticket) -> None:
        """Let a deferrable `ticket` search before the deferrable ones, for a caller
        that now waits for its result and is not deferrable itself.
        """
        with self._changed:
            if not ticket.deferrable:
                return
            ticket.deferrable = False
            if ticket.queued:
                self._waiting += 1
            self._changed.notify_all()

    def wait_while_holding_back(self, check: Callable[[], None]) -> None:
        """Return when no deferrable search is held back; `check` raises to give up."""
        with self._changed:
            check()
            while self._holding_back:
                self._changed.wait(_WAITING_CHECK_SECONDS)
                check()

    @contextlib.contextmanager
    def holding_back_deferrable(self) -> Iterator[None]:
        with self._changed:
            self._holding_back += 1
        try:
            yield
        finally:
            with self._changed:
                self._holding_back -= 1
                self._changed.notify_all()


class _Running:
    """An analysis that some thread has under way, for the others that ask the same."""

    def __init__(self, deferrable: bool) -> None:
        self.ticket = _Ticket(deferrable)
        self.done = threading.Event()


class Engine:
    """The background processes of Stockfish behind a disk cache.

    Each process starts with the first analysis that is not on disk and needs it,
    and runs one analysis at a time. The same analysis is never made twice at once.
    `close` ends them all.
    """

    def __init__(self, settings: EngineConfig, data_dir: Path) -> None:
        self._cache = data_dir / _CACHE_DIRECTORY
        count = settings.background.processes
        self._turns = _SearchTurns(count)
        self._processes = [
            EngineProcess(settings.path, settings.background) for _ in range(count)
        ]
        self._closed = threading.Event()
        # Guards `_running`.
        self._registry = threading.Lock()
        self._running: dict[str, _Running] = {}

    @property
    def processes(self) -> int:
        """How many analyses can search at once."""
        return len(self._processes)

    def analyse(
        self,
        board: chess.Board,
        depth: int,
        lines: int,
        abandonment: Abandonment | None = None,
        *,
        deferrable: bool = False,
    ) -> Analysis:
        """The best `lines` moves, or a line for every legal move when there are fewer.

        Raises `AnalysisAbandoned` when `abandonment` ends the analysis first. Only
        the analyses of that abandonment end then: no other one is interrupted.

        A `deferrable` analysis searches after every other one that waits, and not
        inside `holding_back_deferrable`. A search that has begun is not
        interrupted for a later one.
        """
        require_possible(board)
        count = min(lines, board.legal_moves.count())
        return self._cached(
            board, depth, count, None, abandonment or Abandonment(), deferrable
        )

    def holding_back_deferrable(self) -> contextlib.AbstractContextManager[None]:
        """Inside the block no deferrable analysis starts a search, also between others.

        For work that asks for one analysis after another and should not wait for a
        deferrable one in between.
        """
        return self._turns.holding_back_deferrable()

    def wait_while_holding_back(self, abandonment: Abandonment) -> None:
        """Return once no block of `holding_back_deferrable` is open.

        Raises `AnalysisAbandoned` when `abandonment` ends the wait, and
        `EngineError` when the engine is closed.
        """

        def still_wanted() -> None:
            abandonment.check()
            self._require_open()

        self._turns.wait_while_holding_back(still_wanted)

    def evaluate_moves(
        self, board: chess.Board, depth: int, moves: Iterable[chess.Move]
    ) -> Analysis:
        """Evaluate `moves` together with the engine's best move, in one analysis."""
        require_possible(board)
        wanted = {_legal(board, move) for move in moves}
        best = self.analyse(board, depth, 1)
        if not best.lines:
            return best
        wanted.add(best.lines[0].move)
        if len(wanted) == 1:
            return best
        ordered = sorted(wanted, key=chess.Move.uci)
        return self._cached(board, depth, len(ordered), ordered, Abandonment(), False)

    def close(self) -> None:
        """End the processes, also in the middle of an analysis; no new one starts."""
        self._closed.set()
        for process in self._processes:
            process.close()

    def _require_open(self) -> None:
        if self._closed.is_set():
            raise EngineError("Silnik jest zamknięty.")

    def _cached(
        self,
        board: chess.Board,
        depth: int,
        count: int,
        moves: list[chess.Move] | None,
        abandonment: Abandonment,
        deferrable: bool,
    ) -> Analysis:
        if count == 0:
            return Analysis(())
        position = evaluated_position(board)
        key = {
            "position": position,
            "depth": depth,
            "lines": count,
            "moves": None if moves is None else [move.uci() for move in moves],
        }
        digest = hashlib.sha256(json.dumps(key, sort_keys=True).encode("utf-8")).hexdigest()
        path = self._cache / f"{digest}.json"

        def still_wanted() -> None:
            abandonment.check()
            self._require_open()

        while True:
            # A stored result is returned without waiting for a running analysis.
            stored = _read(path, key)
            if stored is not None:
                return stored
            with self._registry:
                running = self._running.get(digest)
                owner = running is None
                if running is None:
                    running = self._running[digest] = _Running(deferrable)
            if owner:
                break
            # Another thread makes it: wait for that one, and make it when that one fails.
            if not deferrable:
                self._turns.upgrade(running.ticket)
            while not running.done.wait(_WAITING_CHECK_SECONDS):
                still_wanted()
        try:
            with self._turns.turn(running.ticket, still_wanted) as process:
                # Another call, or another run of the application, may have stored it.
                stored = _read(path, key)
                if stored is not None:
                    return stored
                analysis = self._search(
                    process, chess.Board(f"{position} 1"), depth, count, moves, abandonment
                )
                write_json(
                    path,
                    {
                        "schema_version": _CACHE_SCHEMA_VERSION,
                        "key": key,
                        "lines": [_line_to_data(line) for line in analysis.lines],
                    },
                )
                return analysis
        finally:
            with self._registry:
                del self._running[digest]
            running.done.set()

    def _search(
        self,
        number: int,
        board: chess.Board,
        depth: int,
        count: int,
        moves: list[chess.Move] | None,
        abandonment: Abandonment,
    ) -> Analysis:
        engine = self._processes[number]
        process = engine.running()
        try:
            search = process.analysis(
                board, chess.engine.Limit(depth=depth), multipv=count, root_moves=moves
            )
            engine.settled(process)
            with abandonment.stopping(lambda: end_search(search)):
                search.wait()
            # A stopped search ends too, with a result that must not be used.
            abandonment.check()
            found = search.multipv
        except PROCESS_FAILURES as error:
            engine.discard(process)
            raise EngineError(f"Silnik przerwał analizę: {error!r}") from error
        lines = tuple(
            line_from_info(info) for info in found if "score" in info and info.get("pv")
        )
        if len(lines) != count:
            engine.discard(process)
            raise EngineError(f"Silnik zwrócił {len(lines)} linii zamiast {count}.")
        return Analysis(lines)


def evaluated_position(board: chess.Board) -> str:
    """Every field of the FEN except the move number, which no evaluation depends on."""
    return board.fen().rsplit(" ", 1)[0]


def line_from_info(info: chess.engine.InfoDict) -> Line:
    """The line that the engine reports with its score and variation."""
    return Line(_from_white(info["score"].white()), tuple(info["pv"]))


def end_search(search: chess.engine.SimpleAnalysisResult) -> None:
    """Tell the engine to end `search`; a finished search is not affected."""
    # The process may have ended, and its search with it.
    with contextlib.suppress(chess.engine.EngineError):
        search.stop()


def _stop(process: chess.engine.SimpleEngine) -> None:
    # Killing, unlike the UCI commands `stop` and `quit`, can never make a running
    # analysis that still has a waiting caller return an unfinished result.
    process.close()
    concurrent.futures.wait([process.returncode], timeout=_EXIT_TIMEOUT_SECONDS)


def require_possible(board: chess.Board) -> None:
    # Stockfish can crash on a position that no game can reach.
    if not board.is_valid():
        raise ValueError(f"niemożliwa pozycja: {board.fen()}")


def _legal(board: chess.Board, move: chess.Move) -> chess.Move:
    """`move` in standard notation, or `ValueError` when it is not legal on `board`."""
    # The null move "0000" parses on any board.
    if not move:
        raise ValueError(f"nielegalny ruch {move.uci()}")
    # Parsing also turns castling written as king-takes-rook into the king's move.
    return board.parse_uci(move.uci())


def _from_white(score: chess.engine.Score) -> chess.engine.PovScore:
    return chess.engine.PovScore(score, chess.WHITE)


def _line_to_data(line: Line) -> dict:
    score = line.score.white()
    evaluation = {"mate": score.mate()} if score.is_mate() else {"cp": score.score()}
    return evaluation | {"moves": [move.uci() for move in line.moves]}


def _line_from_data(data: dict) -> Line:
    score = chess.engine.Mate(data["mate"]) if "mate" in data else chess.engine.Cp(data["cp"])
    return Line(_from_white(score), tuple(chess.Move.from_uci(uci) for uci in data["moves"]))


def _read(path: Path, key: dict) -> Analysis | None:
    """The stored analysis for `key`, or nothing when the file cannot serve it."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None
    if data.get("schema_version") != _CACHE_SCHEMA_VERSION or data.get("key") != key:
        return None
    return Analysis(tuple(_line_from_data(line) for line in data["lines"]))

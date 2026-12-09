"""A stand-in for the Stockfish process: each test says what a search finds and when it ends.

A test module imports the `processes` fixture to use it.
"""

import concurrent.futures
import queue
import threading
from collections.abc import Callable

import chess
import chess.engine
import pytest
from chess.engine import Cp, PovScore

WAIT_SECONDS = 10
_END = object()


class SubstituteSearch:
    def __init__(
        self,
        board: chess.Board,
        limit: chess.engine.Limit | None,
        multipv: int,
        ends_when_stopped: bool,
        process: "SubstituteProcess",
    ) -> None:
        self.process = process
        self.board = board.copy()
        self.limit = limit
        self.count = multipv
        self.stopped = threading.Event()
        self.ended = threading.Event()
        self.multipv: list[dict] = [{}]
        self._ends_when_stopped = ends_when_stopped
        self._infos: queue.Queue = queue.Queue()

    def post(self, info: dict) -> None:
        number = info.get("multipv", 1)
        while len(self.multipv) < number:
            self.multipv.append({})
        self.multipv[number - 1].update(info)
        self._infos.put(info)

    def report(self, depth: int, *lines: tuple[str, int]) -> None:
        """One complete report: for each line its moves in UCI and White's centipawns."""
        for number, (moves, centipawns) in enumerate(lines, start=1):
            self.post(info(depth, number, moves, centipawns))

    def end(self) -> None:
        """The engine's best move: nothing follows it."""
        self.ended.set()
        self._infos.put(_END)

    def fail(self, error: Exception | None = None) -> None:
        self.ended.set()
        self._infos.put(
            error or chess.engine.EngineTerminatedError("engine process died unexpectedly")
        )

    def stop(self) -> None:
        self.stopped.set()
        if self._ends_when_stopped:
            self.end()

    def wait(self) -> None:
        for _ in self:
            pass

    def __iter__(self):
        while True:
            item = self._infos.get(timeout=WAIT_SECONDS)
            if item is _END:
                return
            if isinstance(item, Exception):
                raise item
            yield item


def info(depth: int, number: int, moves: str, centipawns: int) -> dict:
    return {
        "depth": depth,
        "multipv": number,
        "score": PovScore(Cp(centipawns), chess.WHITE),
        "pv": [chess.Move.from_uci(uci) for uci in moves.split()],
    }


class SubstituteProcess:
    def __init__(self, started: "SubstituteProcesses", timeout: float) -> None:
        self.returncode: concurrent.futures.Future[int] = concurrent.futures.Future()
        self.options: dict = {}
        self.searches: list[SubstituteSearch] = []
        self._started = started
        # What python-chess bounds a command that waits for the process with.
        self.timeout = timeout
        self._ready = False

    def configure(self, options: dict) -> None:
        self.options.update(options)

    def _get_ready(self) -> None:
        """Ready once the process has got through its start, which takes the time the test
        gave it: a longer one than `timeout` fails as it does in python-chess, but at once.
        """
        if not self._ready:
            if self._started.startup_seconds > self.timeout:
                raise TimeoutError
            self._ready = True

    def analysis(self, board, limit=None, *, multipv=None, root_moves=None) -> SubstituteSearch:
        if self.returncode.done():
            raise chess.engine.EngineTerminatedError("engine process died unexpectedly")
        # python-chess has the start of the first search wait for the process.
        self._get_ready()
        search = SubstituteSearch(
            board, limit, multipv, self._started.end_when_stopped, self
        )
        self.searches.append(search)
        self._started.searches.put(search)
        return search

    def close(self) -> None:
        if not self.returncode.done():
            self.returncode.set_result(-9)
            for search in self.searches:
                if not search.ended.is_set():
                    search.fail()

    def die(self) -> None:
        self.close()


class SubstituteProcesses:
    def __init__(self) -> None:
        self.processes: list[SubstituteProcess] = []
        self.searches: queue.Queue[SubstituteSearch] = queue.Queue()
        # False: a stopped search goes on until the test ends it.
        self.end_when_stopped = True
        # How long a new process takes to answer `uci`, and then to get ready for its first
        # search, in seconds that pass at once.
        self.initialization_seconds = 0.0
        self.startup_seconds = 0.0

    def start(self, *args, timeout: float = 10.0, **options) -> SubstituteProcess:
        """Start a process as `popen_uci` does, with python-chess's default limit."""
        # python-chess gives up a start that takes longer than the limit.
        if self.initialization_seconds > timeout:
            raise TimeoutError
        process = SubstituteProcess(self, timeout)
        self.processes.append(process)
        return process

    def next_search(self) -> SubstituteSearch:
        """The next search that starts, in start order."""
        return self.searches.get(timeout=WAIT_SECONDS)


@pytest.fixture
def processes(monkeypatch) -> SubstituteProcesses:
    started = SubstituteProcesses()
    monkeypatch.setattr(chess.engine.SimpleEngine, "popen_uci", started.start)
    return started


class Answering:
    """Answers every search of the substitute engine with the first legal moves, as many as
    it asks for, each with the centipawns that `rate` gives its position; level by default.
    """

    def __init__(
        self, processes: SubstituteProcesses, rate: Callable[[chess.Board], int] = lambda board: 0
    ) -> None:
        self.processes = processes
        self.positions: list[str] = []
        self.searched: list[SubstituteSearch] = []
        self._rate = rate
        self.paused = threading.Event()
        self._stopping = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        while not self._stopping.is_set():
            if self.paused.is_set() or self.processes.searches.empty():
                self._stopping.wait(0.01)
                continue
            search = self.processes.searches.get()
            self.positions.append(search.board.epd())
            self.searched.append(search)
            moves = sorted(search.board.legal_moves, key=chess.Move.uci)[: search.count]
            centipawns = self._rate(search.board)
            search.report(search.limit.depth, *((move.uci(), centipawns) for move in moves))
            search.end()

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stopping.set()
        self._thread.join(5)

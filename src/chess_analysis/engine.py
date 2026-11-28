"""Analyse positions with Stockfish and keep the results on disk.

A result is stored under everything the engine is asked: the position without
its history and move number, the depth, the number of lines and, when the
analysis is limited to certain moves, those moves.
"""

import concurrent.futures
import hashlib
import json
import threading
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import chess
import chess.engine

from chess_analysis.config import EngineConfig
from chess_analysis.json_files import write_json

_CACHE_DIRECTORY = Path("cache", "engine")
_CACHE_SCHEMA_VERSION = 1
_EXIT_TIMEOUT_SECONDS = 5
# python-chess reports a dead process with its own errors or, when its event loop
# ends first, by cancelling the call. Starting the process can fail with OSError.
_PROCESS_FAILURES = (chess.engine.EngineError, concurrent.futures.CancelledError, OSError)


class EngineError(Exception):
    """The engine could not analyse a position; a later call starts it again."""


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


class Engine:
    """Stockfish behind a disk cache.

    The process starts with the first analysis that is not on disk and runs one
    analysis at a time. `close` ends it.
    """

    def __init__(self, settings: EngineConfig, data_dir: Path) -> None:
        self._settings = settings
        self._cache = data_dir / _CACHE_DIRECTORY
        self._analysing = threading.Lock()
        # Guards the process handle, which `close` takes while an analysis runs.
        self._handling_process = threading.Lock()
        self._process: chess.engine.SimpleEngine | None = None
        self._closed = False

    def analyse(self, board: chess.Board, depth: int, lines: int) -> Analysis:
        """The best `lines` moves, or a line for every legal move when there are fewer."""
        _require_possible(board)
        return self._cached(board, depth, min(lines, board.legal_moves.count()), None)

    def evaluate_moves(
        self, board: chess.Board, depth: int, moves: Iterable[chess.Move]
    ) -> Analysis:
        """Evaluate `moves` together with the engine's best move, in one analysis."""
        _require_possible(board)
        wanted = {_legal(board, move) for move in moves}
        best = self.analyse(board, depth, 1)
        if not best.lines:
            return best
        wanted.add(best.lines[0].move)
        if len(wanted) == 1:
            return best
        return self._cached(board, depth, len(wanted), sorted(wanted, key=chess.Move.uci))

    def close(self) -> None:
        """End the process, also in the middle of an analysis; no new one starts."""
        with self._handling_process:
            self._closed = True
            process, self._process = self._process, None
        if process is not None:
            _stop(process)

    def _cached(
        self, board: chess.Board, depth: int, count: int, moves: list[chess.Move] | None
    ) -> Analysis:
        if count == 0:
            return Analysis(())
        # Every field of the FEN except the move number, which no evaluation depends on.
        position = board.fen().rsplit(" ", 1)[0]
        key = {
            "position": position,
            "depth": depth,
            "lines": count,
            "moves": None if moves is None else [move.uci() for move in moves],
        }
        digest = hashlib.sha256(json.dumps(key, sort_keys=True).encode("utf-8")).hexdigest()
        path = self._cache / f"{digest}.json"
        # A stored result is returned without waiting for a running analysis.
        stored = _read(path, key)
        if stored is not None:
            return stored
        with self._analysing:
            # Another call may have stored it while this one waited.
            stored = _read(path, key)
            if stored is not None:
                return stored
            analysis = self._search(chess.Board(f"{position} 1"), depth, count, moves)
            write_json(
                path,
                {
                    "schema_version": _CACHE_SCHEMA_VERSION,
                    "key": key,
                    "lines": [_line_to_data(line) for line in analysis.lines],
                },
            )
            return analysis

    def _search(
        self, board: chess.Board, depth: int, count: int, moves: list[chess.Move] | None
    ) -> Analysis:
        process = self._running_process()
        try:
            found = process.analyse(
                board, chess.engine.Limit(depth=depth), multipv=count, root_moves=moves
            )
        except _PROCESS_FAILURES as error:
            self._discard(process)
            raise EngineError(f"Silnik przerwał analizę: {error!r}") from error
        lines = tuple(
            Line(_from_white(info["score"].white()), tuple(info["pv"]))
            for info in found
            if "score" in info and info.get("pv")
        )
        if len(lines) != count:
            self._discard(process)
            raise EngineError(f"Silnik zwrócił {len(lines)} linii zamiast {count}.")
        return Analysis(lines)

    def _running_process(self) -> chess.engine.SimpleEngine:
        with self._handling_process:
            if self._closed:
                raise EngineError("Silnik jest zamknięty.")
            if self._process is not None and self._process.returncode.done():
                # It died between two analyses.
                self._process.close()
                self._process = None
            if self._process is None:
                self._process = self._start()
            return self._process

    def _start(self) -> chess.engine.SimpleEngine:
        path = self._settings.path
        try:
            process = chess.engine.SimpleEngine.popen_uci(str(path))
        except _PROCESS_FAILURES as error:
            raise EngineError(f"Nie można uruchomić silnika {path}: {error!r}") from error
        try:
            process.configure(
                {"Threads": self._settings.threads, "Hash": self._settings.hash_mb}
            )
        except _PROCESS_FAILURES as error:
            _stop(process)
            raise EngineError(f"Silnik {path} odrzucił ustawienia: {error}") from error
        return process

    def _discard(self, process: chess.engine.SimpleEngine) -> None:
        with self._handling_process:
            if self._process is process:
                self._process = None
        _stop(process)


def _stop(process: chess.engine.SimpleEngine) -> None:
    # Killing, unlike the UCI commands `stop` and `quit`, can never make a running
    # analysis return an unfinished result.
    process.close()
    concurrent.futures.wait([process.returncode], timeout=_EXIT_TIMEOUT_SECONDS)


def _require_possible(board: chess.Board) -> None:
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

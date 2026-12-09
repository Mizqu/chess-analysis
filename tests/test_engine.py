"""Position analysis. Tests marked `engine` run the real Stockfish."""

import json
import logging
import math
import os
import signal
import sys
import threading
import time
from pathlib import Path

import chess
import pytest
from chess.engine import Cp
from engine_substitute import processes  # noqa: F401  (the fixture)

from chess_analysis.config import EngineConfig
from chess_analysis.engine import Abandonment, AnalysisAbandoned, Engine, EngineError
from chess_analysis.move_quality import expected_score, move_loss

DEPTH = 8
# Stockfish behind a proxy that answers its start late, and how late.
SLOW_START = Path(__file__).with_name("slow_start_engine.py")
SLOW_START_SECONDS = 11
# Deep enough that one thread is still searching when a test interrupts it.
ENDLESS_DEPTH = 60
WAIT_SECONDS = 20

START = chess.STARTING_FEN
AFTER_E4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
WHITE_MATES_IN_ONE = "6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1"
BLACK_MATES_IN_ONE = "r5k1/5ppp/8/8/8/8/5PPP/6K1 b - - 0 1"
CHECKMATE = "R5k1/5ppp/8/8/8/8/5PPP/6K1 b - - 0 1"
STALEMATE = "7k/5Q2/6K1/8/8/8/8/8 b - - 0 1"
TWO_LEGAL_MOVES = "k7/8/8/8/8/8/8/K6r w - - 0 1"
CASTLING = "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1"
WHITE_WITHOUT_QUEEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNB1KBNR {turn} KQkq - 0 1"


def settings(path: Path, **change) -> EngineConfig:
    values = {
        "path": str(path),
        "live": {"threads": 1, "hash_mb": 16},
        "background": {"threads": 1, "hash_mb": 16, "processes": 1},
        "build_depth": DEPTH,
        "analysis_depth": DEPTH,
        "analysis_lines": 3,
        "prepare_games_in_progress": True,
    }
    return EngineConfig(**(values | change))


def moves(*ucis: str) -> list[chess.Move]:
    return [chess.Move.from_uci(uci) for uci in ucis]


def first_moves(analysis) -> list[str]:
    return [line.move.uci() for line in analysis.lines]


@pytest.fixture
def data_dir(tmp_path) -> Path:
    return tmp_path / "data"


@pytest.fixture
def make_engine(data_dir):
    """Engines that share one data directory and are closed after the test."""
    made: list[Engine] = []

    def make(path: Path, **change) -> Engine:
        engine = Engine(settings(path, **change), data_dir)
        made.append(engine)
        return engine

    yield make
    for engine in made:
        engine.close()


@pytest.fixture
def engine(make_engine, stockfish_path) -> Engine:
    return make_engine(stockfish_path)


@pytest.fixture
def unusable_path(tmp_path) -> Path:
    path = tmp_path / "not-an-engine.exe"
    path.write_bytes(b"")
    return path


@pytest.fixture
def unusable_engine(make_engine, unusable_path) -> Engine:
    """An engine that fails whenever the answer is not already on disk."""
    return make_engine(unusable_path)


def kill(process) -> None:
    os.kill(process.transport.get_pid(), signal.SIGTERM)
    process.returncode.result(timeout=WAIT_SECONDS)


class RunningAnalysis:
    """An analysis in another thread that does not end by itself."""

    def __init__(
        self,
        engine: Engine,
        processes: list,
        *,
        fen: str = START,
        abandonment: Abandonment | None = None,
    ) -> None:
        self.outcome = None
        self._thread = threading.Thread(
            target=self._run, args=(engine, fen, abandonment), daemon=True
        )
        self._thread.start()
        deadline = time.monotonic() + WAIT_SECONDS
        while not processes:
            assert time.monotonic() < deadline, "the engine did not start"
            time.sleep(0.01)
        time.sleep(0.5)
        assert self.running(), f"the analysis ended too early: {self.outcome!r}"

    def _run(self, engine: Engine, fen: str, abandonment: Abandonment | None) -> None:
        try:
            self.outcome = engine.analyse(chess.Board(fen), ENDLESS_DEPTH, 5, abandonment)
        except Exception as error:
            self.outcome = error

    def running(self) -> bool:
        return self._thread.is_alive()

    def result(self):
        self._thread.join(WAIT_SECONDS)
        assert not self._thread.is_alive(), "the analysis did not end"
        return self.outcome


@pytest.mark.engine
def test_starting_the_process_and_the_first_search_log_no_warning(
    make_engine, stockfish_path, caplog
):
    # Stockfish answers a changed thread count with a line of its own ("info string
    # Using 2 threads"), which python-chess logs as unexpected whenever it reads the line
    # while it only waits for readiness.
    engine = make_engine(
        stockfish_path, background={"threads": 2, "hash_mb": 16, "processes": 1}
    )

    with caplog.at_level(logging.DEBUG):
        engine.analyse(chess.Board(START), DEPTH, 1)

    assert [r for r in caplog.records if r.levelno >= logging.WARNING] == []


@pytest.mark.engine
def test_a_real_process_slower_to_start_than_the_limit_of_the_library_analyses_without_warning(
    make_engine, stockfish_path, caplog, monkeypatch
):
    # The real python-chess against Stockfish behind a proxy that holds back the first `uci`
    # and the first `isready` by 11 s each: the process start and its first search.
    popen_uci = chess.engine.SimpleEngine.popen_uci

    def slow(command, **options):
        proxy = [sys.executable, str(SLOW_START), command, str(SLOW_START_SECONDS)]
        return popen_uci(proxy, **options)

    monkeypatch.setattr(chess.engine.SimpleEngine, "popen_uci", slow)
    engine = make_engine(
        stockfish_path, background={"threads": 2, "hash_mb": 16, "processes": 1}
    )

    with caplog.at_level(logging.DEBUG):
        analysis = engine.analyse(chess.Board(START), DEPTH, 1)

    assert len(analysis.lines) == 1
    assert [r for r in caplog.records if r.levelno >= logging.WARNING] == []


@pytest.mark.engine
@pytest.mark.parametrize("fen", [START, AFTER_E4], ids=["white", "black"])
@pytest.mark.parametrize("count", [1, 3, 10])
def test_requested_number_of_lines_comes_best_first(engine, fen, count):
    board = chess.Board(fen)

    analysis = engine.analyse(board, DEPTH, count)

    assert len(analysis.lines) == count
    assert len(set(first_moves(analysis))) == count
    for line in analysis.lines:
        replay = board.copy()
        for move in line.moves:
            assert replay.is_legal(move)
            replay.push(move)
    scores = [expected_score(line.score, board.turn) for line in analysis.lines]
    assert scores == sorted(scores, reverse=True)
    assert board.fen() == fen


@pytest.mark.engine
def test_a_position_with_fewer_legal_moves_gives_a_line_for_each(engine):
    analysis = engine.analyse(chess.Board(TWO_LEGAL_MOVES), DEPTH, 10)

    assert sorted(first_moves(analysis)) == ["a1a2", "a1b2"]


@pytest.mark.parametrize("fen", [CHECKMATE, STALEMATE], ids=["checkmate", "stalemate"])
def test_a_finished_position_has_no_lines_and_needs_no_engine(unusable_engine, fen):
    assert unusable_engine.analyse(chess.Board(fen), DEPTH, 3).lines == ()
    assert unusable_engine.evaluate_moves(chess.Board(fen), DEPTH, []).lines == ()


@pytest.mark.engine
@pytest.mark.parametrize(
    ("fen", "move", "mate_for_white"),
    [(WHITE_MATES_IN_ONE, "a1a8", 1), (BLACK_MATES_IN_ONE, "a8a1", -1)],
    ids=["white", "black"],
)
def test_mate_in_one_is_found(engine, fen, move, mate_for_white):
    board = chess.Board(fen)

    best = engine.analyse(board, DEPTH, 1).lines[0]

    assert best.moves == tuple(moves(move))
    assert best.score.white().mate() == mate_for_white
    assert expected_score(best.score, board.turn) == 1.0


@pytest.mark.engine
@pytest.mark.parametrize("turn", ["w", "b"])
def test_scores_read_from_white_whoever_moves(engine, turn):
    board = chess.Board(WHITE_WITHOUT_QUEEN.format(turn=turn))

    best = engine.analyse(board, DEPTH, 1).lines[0]

    assert best.score.white() < Cp(-300)
    assert expected_score(best.score, chess.BLACK) > 0.75


@pytest.mark.engine
@pytest.mark.parametrize(
    ("fen", "candidates"),
    [(START, ["g2g4", "f2f3"]), (AFTER_E4, ["g7g5", "f7f6"])],
    ids=["white", "black"],
)
def test_evaluated_moves_come_with_the_best_move_in_one_analysis(engine, fen, candidates):
    board = chess.Board(fen)
    best = engine.analyse(board, DEPTH, 1).lines[0].move

    analysis = engine.evaluate_moves(board, DEPTH, moves(*candidates))

    assert sorted(first_moves(analysis)) == sorted([best.uci(), *candidates])
    top = analysis.lines[0]
    assert top.move.uci() not in candidates
    for line in analysis.lines[1:]:
        assert move_loss(top.score, line.score, board.turn) > 0.02


@pytest.mark.engine
def test_the_best_move_is_not_listed_twice(engine):
    board = chess.Board(WHITE_MATES_IN_ONE)

    analysis = engine.evaluate_moves(board, DEPTH, moves("a1a8", "h2h3", "h2h3"))

    assert first_moves(analysis) == ["a1a8", "h2h3"]
    assert analysis.lines[0].score.white().mate() == 1


@pytest.mark.engine
def test_the_best_move_alone_needs_no_second_analysis(engine, data_dir):
    board = chess.Board(WHITE_MATES_IN_ONE)

    analysis = engine.evaluate_moves(board, DEPTH, moves("a1a8"))

    assert first_moves(analysis) == ["a1a8"]
    assert analysis == engine.analyse(board, DEPTH, 1)
    assert len(list(data_dir.rglob("*.json"))) == 1


@pytest.mark.engine
def test_castling_written_as_king_takes_rook_is_evaluated_as_castling(engine):
    analysis = engine.evaluate_moves(chess.Board(CASTLING), DEPTH, moves("e1h1", "e1c1"))

    assert {"e1g1", "e1c1"} <= set(first_moves(analysis))
    assert "e1h1" not in first_moves(analysis)


@pytest.mark.parametrize("move", ["e2e5", "e7e5", "0000"])
def test_an_illegal_move_is_refused(unusable_engine, move):
    with pytest.raises(ValueError, match=move):
        unusable_engine.evaluate_moves(chess.Board(), DEPTH, moves(move))


@pytest.mark.parametrize(
    "fen",
    ["8/8/8/8/8/8/8/8 w - - 0 1", "4k3/8/8/8/8/8/8/4R1K1 w - - 0 1"],
    ids=["no kings", "side not to move in check"],
)
def test_an_impossible_position_is_refused_before_the_engine_sees_it(unusable_engine, fen):
    with pytest.raises(ValueError, match="pozycja"):
        unusable_engine.analyse(chess.Board(fen), DEPTH, 1)


@pytest.mark.engine
def test_depth_lines_and_settings_reach_the_engine(make_engine, stockfish_path, caplog):
    engine = make_engine(stockfish_path, background={"threads": 2, "hash_mb": 32, "processes": 1})

    with caplog.at_level(logging.DEBUG, logger="chess.engine"):
        engine.analyse(chess.Board(), 11, 4)

    sent = [record.getMessage().partition(" << ")[2] for record in caplog.records]
    assert "setoption name Threads value 2" in sent
    assert "setoption name Hash value 32" in sent
    assert "setoption name MultiPV value 4" in sent
    assert "go depth 11" in sent


@pytest.mark.engine
def test_a_repeated_analysis_is_read_from_disk(engine, make_engine, unusable_path, data_dir):
    board = chess.Board(AFTER_E4)
    lines = engine.analyse(board, DEPTH, 3)
    evaluation = engine.evaluate_moves(board, DEPTH, moves("g7g5"))
    engine.close()

    reader = make_engine(unusable_path)

    assert reader.analyse(board, DEPTH, 3) == lines
    assert reader.evaluate_moves(board, DEPTH, moves("g7g5")) == evaluation
    stored = list(data_dir.rglob("*.json"))
    assert len(stored) == 3  # three lines, the best move, the evaluated moves
    assert all(json.loads(path.read_text(encoding="utf-8"))["schema_version"] == 1 for path in stored)
    assert not [path for path in data_dir.rglob("*") if path.is_file() and path not in stored]


@pytest.mark.engine
def test_a_mate_score_survives_the_disk(engine, make_engine, unusable_path):
    board = chess.Board(BLACK_MATES_IN_ONE)
    fresh = engine.analyse(board, DEPTH, 2)

    cached = make_engine(unusable_path).analyse(board, DEPTH, 2)

    assert cached == fresh
    assert cached.lines[0].score.white().mate() == -1


@pytest.mark.engine
def test_requests_for_the_same_lines_share_one_cache_entry(engine, make_engine, unusable_path):
    board = chess.Board(TWO_LEGAL_MOVES)
    fresh = engine.analyse(board, DEPTH, 10)

    assert make_engine(unusable_path).analyse(board, DEPTH, 2) == fresh


@pytest.mark.engine
def test_the_move_number_and_the_history_do_not_split_the_cache(
    engine, make_engine, unusable_path
):
    fresh = engine.analyse(chess.Board(AFTER_E4), DEPTH, 2)
    reader = make_engine(unusable_path)
    played = chess.Board()
    played.push_san("e4")

    assert reader.analyse(played, DEPTH, 2) == fresh
    assert reader.analyse(chess.Board(AFTER_E4.replace(" 0 1", " 0 7")), DEPTH, 2) == fresh


@pytest.mark.engine
@pytest.mark.parametrize(
    ("fen", "depth", "count", "candidates"),
    [
        (START, DEPTH, 2, None),
        (AFTER_E4, DEPTH + 1, 2, None),
        (AFTER_E4, DEPTH, 3, None),
        (AFTER_E4.replace(" b ", " w "), DEPTH, 2, None),
        (AFTER_E4.replace("KQkq", "KQ"), DEPTH, 2, None),
        (AFTER_E4.replace(" 0 1", " 40 1"), DEPTH, 2, None),
        (AFTER_E4, DEPTH, 2, ["a7a6"]),
    ],
    ids=["position", "depth", "lines", "turn", "castling", "fifty-move clock", "moves"],
)
def test_a_different_request_is_not_served_from_the_cache(
    engine, make_engine, unusable_path, fen, depth, count, candidates
):
    engine.analyse(chess.Board(AFTER_E4), DEPTH, 2)
    engine.evaluate_moves(chess.Board(AFTER_E4), DEPTH, moves("h7h6"))
    reader = make_engine(unusable_path)
    board = chess.Board(fen)

    with pytest.raises(EngineError):
        if candidates is None:
            reader.analyse(board, depth, count)
        else:
            reader.evaluate_moves(board, depth, moves(*candidates))


@pytest.mark.engine
@pytest.mark.parametrize(
    "damage",
    [b"{", b"\xff", b'{"schema_version": 0}'],
    ids=["cut short", "not text", "another schema"],
)
def test_an_unusable_cache_file_is_replaced(engine, make_engine, unusable_path, data_dir, damage):
    board = chess.Board(WHITE_MATES_IN_ONE)
    engine.analyse(board, DEPTH, 1)
    [stored] = data_dir.rglob("*.json")
    stored.write_bytes(damage)

    analysis = engine.analyse(board, DEPTH, 1)

    assert first_moves(analysis) == ["a1a8"]
    assert make_engine(unusable_path).analyse(board, DEPTH, 1) == analysis


def test_a_program_that_is_not_an_engine_is_reported_with_its_path(unusable_engine, unusable_path):
    with pytest.raises(EngineError) as caught:
        unusable_engine.analyse(chess.Board(), DEPTH, 1)

    assert str(unusable_path) in str(caught.value)


@pytest.mark.engine
def test_a_setting_the_engine_rejects_leaves_no_process(
    make_engine, stockfish_path, engine_processes
):
    engine = make_engine(stockfish_path, background={"threads": 1, "hash_mb": 10**9, "processes": 1})

    with pytest.raises(EngineError, match="Hash"):
        engine.analyse(chess.Board(), DEPTH, 1)

    assert engine_processes[0].returncode.done()


@pytest.mark.engine
def test_a_crash_fails_the_running_analysis_and_the_next_one_restarts(
    engine, engine_processes, data_dir
):
    running = RunningAnalysis(engine, engine_processes)

    kill(engine_processes[0])

    assert isinstance(running.result(), EngineError)
    assert list(data_dir.rglob("*.json")) == []
    assert len(engine.analyse(chess.Board(), DEPTH, 2).lines) == 2
    assert len(engine_processes) == 2


@pytest.mark.engine
def test_a_crash_between_analyses_is_repaired_by_the_next_one(engine, engine_processes):
    engine.analyse(chess.Board(), DEPTH, 1)
    kill(engine_processes[0])

    assert len(engine.analyse(chess.Board(), DEPTH, 2).lines) == 2
    assert len(engine_processes) == 2


@pytest.mark.engine
def test_one_process_serves_consecutive_analyses(engine, engine_processes):
    engine.analyse(chess.Board(), DEPTH, 1)
    engine.analyse(chess.Board(AFTER_E4), DEPTH, 1)

    assert len(engine_processes) == 1


@pytest.mark.engine
def test_closing_ends_the_process_for_good(engine, engine_processes):
    engine.analyse(chess.Board(), DEPTH, 1)

    engine.close()

    assert engine_processes[0].returncode.done()
    with pytest.raises(EngineError):
        engine.analyse(chess.Board(AFTER_E4), DEPTH, 1)
    assert len(engine_processes) == 1
    engine.close()


@pytest.mark.engine
def test_closing_interrupts_a_running_analysis_and_stores_nothing(
    engine, engine_processes, data_dir
):
    running = RunningAnalysis(engine, engine_processes)

    engine.close()

    assert engine_processes[0].returncode.done()
    assert isinstance(running.result(), EngineError)
    assert list(data_dir.rglob("*.json")) == []


@pytest.mark.engine
def test_a_stored_analysis_does_not_wait_for_a_running_one(
    engine, make_engine, stockfish_path, engine_processes
):
    stored = make_engine(stockfish_path).analyse(chess.Board(AFTER_E4), DEPTH, 1)
    engine_processes.clear()
    running = RunningAnalysis(engine, engine_processes)
    answered = []
    reader = threading.Thread(
        target=lambda: answered.append(engine.analyse(chess.Board(AFTER_E4), DEPTH, 1)),
        daemon=True,
    )

    reader.start()
    reader.join(WAIT_SECONDS / 4)

    assert answered == [stored]
    engine.close()
    running.result()


@pytest.mark.engine
def test_concurrent_requests_search_one_at_a_time_and_once_each(engine, caplog):
    depth = 12
    positions = [START, AFTER_E4, CASTLING, START, AFTER_E4, CASTLING]
    found = {}

    def run(index: int, fen: str) -> None:
        found[index] = engine.analyse(chess.Board(fen), depth, 2)

    threads = [threading.Thread(target=run, args=item) for item in enumerate(positions)]
    with caplog.at_level(logging.DEBUG, logger="chess.engine"):
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(WAIT_SECONDS)

    sent = [record.getMessage().partition(" << ")[2] for record in caplog.records]
    # The engine is never told to cut a search short for the next one.
    assert "stop" not in sent
    assert sent.count(f"go depth {depth}") == 3
    assert [found[index] for index in range(3)] == [found[index] for index in range(3, 6)]
    assert all(len(analysis.lines) == 2 for analysis in found.values())


def test_closing_an_engine_that_never_started_is_harmless(unusable_engine):
    unusable_engine.close()
    unusable_engine.close()

    with pytest.raises(EngineError):
        unusable_engine.analyse(chess.Board(), DEPTH, 1)


@pytest.mark.engine
def test_abandoning_a_running_analysis_ends_it_stores_nothing_and_keeps_the_process(
    engine, engine_processes, data_dir
):
    abandonment = Abandonment()
    running = RunningAnalysis(engine, engine_processes, abandonment=abandonment)

    abandonment.abandon()

    assert isinstance(running.result(), AnalysisAbandoned)
    assert list(data_dir.rglob("*.json")) == []
    assert not engine_processes[0].returncode.done()
    assert len(engine.analyse(chess.Board(AFTER_E4), DEPTH, 2).lines) == 2
    assert len(engine_processes) == 1


@pytest.mark.engine
def test_an_analysis_abandoned_while_it_waits_leaves_the_running_one_alone(
    engine, engine_processes, data_dir, caplog
):
    # Stands for an analysis of a repertoire build, which nobody abandons.
    building = RunningAnalysis(engine, engine_processes)
    abandonment = Abandonment()
    outcome = []

    def browse() -> None:
        try:
            engine.analyse(chess.Board(AFTER_E4), DEPTH, 1, abandonment)
        except AnalysisAbandoned as error:
            outcome.append(error)

    waiting = threading.Thread(target=browse, daemon=True)
    with caplog.at_level(logging.DEBUG, logger="chess.engine"):
        waiting.start()
        waiting.join(0.5)
        assert waiting.is_alive()

        abandonment.abandon()
        waiting.join(WAIT_SECONDS)

    assert len(outcome) == 1
    assert building.running()
    sent = [record.getMessage().partition(" << ")[2] for record in caplog.records]
    assert not [command for command in sent if command == "stop" or command.startswith("go ")]
    assert list(data_dir.rglob("*.json")) == []
    engine.close()
    building.result()


@pytest.mark.engine
def test_an_analysis_that_nobody_abandons_is_not_stopped_by_another_one_s_abandonment(
    engine, engine_processes
):
    abandonment = Abandonment()
    first = RunningAnalysis(engine, engine_processes, abandonment=abandonment)
    abandonment.abandon()
    first.result()
    building = RunningAnalysis(engine, engine_processes, fen=AFTER_E4)

    # A late repetition must not reach the search that runs now.
    abandonment.abandon()
    time.sleep(0.5)

    assert building.running()
    engine.close()
    building.result()


def test_an_analysis_abandoned_before_it_starts_needs_no_engine(unusable_engine, data_dir):
    abandonment = Abandonment()
    abandonment.abandon()

    with pytest.raises(AnalysisAbandoned):
        unusable_engine.analyse(chess.Board(), DEPTH, 1, abandonment)

    assert list(data_dir.rglob("*.json")) == []


@pytest.mark.engine
def test_abandoning_a_finished_analysis_keeps_its_stored_result(
    engine, make_engine, unusable_path
):
    abandonment = Abandonment()
    found = engine.analyse(chess.Board(), DEPTH, 2, abandonment)

    abandonment.abandon()

    assert make_engine(unusable_path).analyse(chess.Board(), DEPTH, 2) == found
    assert len(engine.analyse(chess.Board(AFTER_E4), DEPTH, 1).lines) == 1


class Request:
    """An analysis asked for in another thread."""

    def __init__(self, engine: Engine, fen: str, lines: int = 1, **options) -> None:
        self.outcome = None
        self.thread = threading.Thread(
            target=self._run, args=(engine, fen, lines, options), daemon=True
        )
        self.thread.start()

    def _run(self, engine: Engine, fen: str, lines: int, options: dict) -> None:
        try:
            self.outcome = engine.analyse(chess.Board(fen), DEPTH, lines, **options)
        except Exception as error:
            self.outcome = error

    def waits(self) -> bool:
        """Whether it still has no outcome after a while."""
        self.thread.join(0.3)
        return self.thread.is_alive()

    def result(self):
        self.thread.join(WAIT_SECONDS)
        assert not self.thread.is_alive(), "the analysis did not end"
        return self.outcome


def finish(search) -> None:
    """Let a search of the substitute end with the one line it was asked for."""
    first = min(search.board.legal_moves, key=chess.Move.uci)
    search.report(DEPTH, (first.uci(), 0))
    search.end()


@pytest.fixture
def substituted(make_engine, unusable_path, processes) -> Engine:
    """An engine over a substitute process."""
    return make_engine(unusable_path)


def test_the_background_settings_configure_the_process(make_engine, unusable_path, processes):
    engine = make_engine(unusable_path, background={"threads": 3, "hash_mb": 48, "processes": 1})

    request = Request(engine, START)
    finish(processes.next_search())

    assert len(request.result().lines) == 1
    assert processes.processes[0].options == {"Threads": 3, "Hash": 48}


@pytest.mark.parametrize(
    "phase", ["initialization_seconds", "startup_seconds"], ids=["uci", "first search"]
)
def test_a_process_slower_to_start_than_the_limit_of_the_library_still_analyses(
    substituted, processes, phase
):
    # A cold start under load: python-chess alone gives up after 10 seconds.
    setattr(processes, phase, 11)

    request = Request(substituted, START)
    finish(processes.next_search())

    assert len(request.result().lines) == 1


def test_a_process_that_is_never_ready_fails_the_analysis_and_leaves_no_process(
    substituted, processes
):
    processes.startup_seconds = math.inf

    request = Request(substituted, START)

    assert isinstance(request.result(), EngineError)
    assert processes.processes[0].returncode.done()


def test_a_deferrable_analysis_searches_when_nothing_else_wants_the_engine(
    substituted, processes
):
    request = Request(substituted, START, deferrable=True)

    finish(processes.next_search())

    assert len(request.result().lines) == 1


def test_a_waiting_analysis_goes_before_a_deferrable_one_that_waited_longer(
    substituted, processes
):
    running = Request(substituted, START)
    search = processes.next_search()
    deferrable = Request(substituted, AFTER_E4, deferrable=True)
    assert deferrable.waits()
    urgent = Request(substituted, CASTLING)
    assert urgent.waits()

    finish(search)

    following = processes.next_search()
    assert following.board.fen() == CASTLING
    finish(following)
    last = processes.next_search()
    assert last.board.fen() == AFTER_E4
    finish(last)
    assert all(len(item.result().lines) == 1 for item in (running, urgent, deferrable))


def test_a_running_deferrable_search_is_finished_before_a_later_analysis(
    substituted, processes
):
    deferrable = Request(substituted, START, deferrable=True)
    search = processes.next_search()
    urgent = Request(substituted, AFTER_E4)

    assert urgent.waits()
    assert not search.stopped.is_set()
    finish(search)

    finish(processes.next_search())
    assert len(deferrable.result().lines) == 1
    assert len(urgent.result().lines) == 1


def test_no_deferrable_analysis_starts_while_it_is_held_back(substituted, processes):
    with substituted.holding_back_deferrable():
        with substituted.holding_back_deferrable():
            pass
        deferrable = Request(substituted, AFTER_E4, deferrable=True)
        assert deferrable.waits()
        urgent = Request(substituted, START)
        search = processes.next_search()
        assert search.board.fen() == START
        finish(search)
        urgent.result()
        # The engine is free, and it is still not the deferrable one's turn.
        assert deferrable.waits()
        assert processes.searches.empty()

    following = processes.next_search()
    assert following.board.fen() == AFTER_E4
    finish(following)
    assert len(deferrable.result().lines) == 1


def test_a_held_back_analysis_can_be_abandoned(substituted, processes):
    abandonment = Abandonment()
    with substituted.holding_back_deferrable():
        deferrable = Request(
            substituted, START, deferrable=True, abandonment=abandonment
        )
        assert deferrable.waits()

        abandonment.abandon()

        assert isinstance(deferrable.result(), AnalysisAbandoned)
    assert processes.processes == []


def test_closing_ends_the_wait_of_a_held_back_analysis(substituted, processes):
    with substituted.holding_back_deferrable():
        deferrable = Request(substituted, START, deferrable=True)
        assert deferrable.waits()

        substituted.close()

        assert isinstance(deferrable.result(), EngineError)
    assert processes.processes == []


# Several background processes.


@pytest.fixture
def pool(make_engine, unusable_path, processes) -> Engine:
    """An engine of two processes over substitutes."""
    return make_engine(
        unusable_path, background={"threads": 1, "hash_mb": 16, "processes": 2}
    )


def test_the_number_of_processes_comes_from_the_settings(pool):
    assert pool.processes == 2


def test_searches_run_on_both_processes_but_never_on_more(pool, processes):
    requests = [Request(pool, fen) for fen in (START, AFTER_E4, CASTLING)]
    first, second = processes.next_search(), processes.next_search()

    assert first.process is not second.process
    assert requests[2].waits()
    assert processes.searches.empty()

    finish(first)
    third = processes.next_search()
    # The third one takes the process that has become free.
    assert third.process is first.process
    finish(second)
    finish(third)
    assert all(len(request.result().lines) == 1 for request in requests)
    assert len(processes.processes) == 2


def test_a_process_starts_only_when_a_search_needs_it(pool, processes):
    request = Request(pool, START)
    finish(processes.next_search())
    request.result()
    Request(pool, AFTER_E4)
    finish(processes.next_search())

    assert len(processes.processes) == 1


def test_the_same_analysis_asked_at_the_same_time_is_made_once(pool, processes):
    requests = [Request(pool, START) for _ in range(3)]
    search = processes.next_search()
    assert all(request.waits() for request in requests)

    finish(search)

    results = [request.result() for request in requests]
    assert results[0] == results[1] == results[2]
    assert len(results[0].lines) == 1
    assert processes.searches.empty()
    assert len(processes.processes) == 1


def test_the_same_position_with_another_number_of_lines_is_another_analysis(pool, processes):
    one = Request(pool, START)
    two = Request(pool, START, lines=2)

    searches = {search.count: search for search in (processes.next_search(), processes.next_search())}

    assert sorted(searches) == [1, 2]
    searches[1].report(DEPTH, ("e2e4", 0))
    searches[1].end()
    searches[2].report(DEPTH, ("e2e4", 0), ("d2d4", 0))
    searches[2].end()
    assert len(one.result().lines) == 1
    assert len(two.result().lines) == 2


def test_when_the_search_of_a_shared_analysis_fails_the_other_asker_makes_it(pool, processes):
    first = Request(pool, START)
    failing = processes.next_search()
    second = Request(pool, START)
    assert second.waits()

    failing.fail()

    assert isinstance(first.result(), EngineError)
    retry = processes.next_search()
    assert retry is not failing
    finish(retry)
    assert len(second.result().lines) == 1


def test_a_non_deferrable_asker_hurries_the_deferrable_search_of_its_analysis(pool, processes):
    busy = [Request(pool, START), Request(pool, AFTER_E4)]
    searches = [processes.next_search(), processes.next_search()]
    queued = Request(pool, CASTLING, deferrable=True)
    assert queued.waits()
    wanted = Request(pool, WHITE_MATES_IN_ONE, deferrable=True)
    assert wanted.waits()
    urgent = Request(pool, WHITE_MATES_IN_ONE)
    assert urgent.waits()

    finish(searches[0])

    following = processes.next_search()
    assert following.board.fen() == WHITE_MATES_IN_ONE
    finish(following)
    finish(searches[1])
    last = processes.next_search()
    assert last.board.fen() == CASTLING
    finish(last)
    assert all(
        len(request.result().lines) == 1 for request in (*busy, queued, wanted, urgent)
    )


def test_a_waiting_analysis_goes_before_a_deferrable_one_on_the_process_that_frees(
    pool, processes
):
    busy = [Request(pool, START), Request(pool, AFTER_E4)]
    searches = [processes.next_search(), processes.next_search()]
    deferrable = Request(pool, CASTLING, deferrable=True)
    assert deferrable.waits()
    urgent = Request(pool, WHITE_MATES_IN_ONE)
    assert urgent.waits()

    finish(searches[1])

    following = processes.next_search()
    assert following.board.fen() == WHITE_MATES_IN_ONE
    assert following.process is searches[1].process
    finish(following)
    finish(searches[0])
    finish(processes.next_search())
    assert all(len(request.result().lines) == 1 for request in (*busy, deferrable, urgent))


def test_no_deferrable_search_starts_on_a_free_process_while_it_is_held_back(pool, processes):
    with pool.holding_back_deferrable():
        deferrable = Request(pool, START, deferrable=True)
        assert deferrable.waits()
        assert processes.searches.empty()

    finish(processes.next_search())
    assert len(deferrable.result().lines) == 1


def test_abandoning_stops_the_searches_on_every_process(pool, processes):
    abandonment = Abandonment()
    requests = [Request(pool, fen, abandonment=abandonment) for fen in (START, AFTER_E4)]
    searches = [processes.next_search(), processes.next_search()]
    bystander = Request(pool, CASTLING, abandonment=Abandonment())
    assert bystander.waits()

    abandonment.abandon()

    assert all(search.stopped.wait(WAIT_SECONDS) for search in searches)
    assert all(isinstance(request.result(), AnalysisAbandoned) for request in requests)
    # The one that waited is not part of the abandonment: it takes a process that is free.
    finish(processes.next_search())
    assert len(bystander.result().lines) == 1


def test_an_abandonment_abandons_the_ones_derived_from_it_and_not_the_other_way_round(
    pool, processes
):
    abandonment = Abandonment()
    derived = abandonment.derive()
    request = Request(pool, START, abandonment=derived)
    search = processes.next_search()

    abandonment.abandon()

    assert search.stopped.wait(WAIT_SECONDS)
    assert isinstance(request.result(), AnalysisAbandoned)
    with pytest.raises(AnalysisAbandoned):
        abandonment.derive().check()
    parent = Abandonment()
    parent.derive().abandon()
    parent.check()


def test_a_crash_of_one_process_leaves_the_other_searching_and_the_next_use_restarts_it(
    pool, processes
):
    doomed, surviving = Request(pool, START), Request(pool, AFTER_E4)
    searches = [processes.next_search(), processes.next_search()]
    by_position = {search.board.fen(): search for search in searches}

    by_position[START].process.die()

    assert isinstance(doomed.result(), EngineError)
    assert surviving.waits()
    assert not by_position[AFTER_E4].process.returncode.done()
    replacement = Request(pool, CASTLING)
    restarted = processes.next_search()
    assert restarted.process not in (by_position[START].process, by_position[AFTER_E4].process)
    assert len(processes.processes) == 3
    finish(restarted)
    finish(by_position[AFTER_E4])
    assert len(surviving.result().lines) == 1
    assert len(replacement.result().lines) == 1


def test_closing_ends_every_process_and_every_wait(pool, processes):
    requests = [Request(pool, fen) for fen in (START, AFTER_E4, CASTLING)]
    processes.next_search(), processes.next_search()
    assert requests[2].waits()

    pool.close()

    assert all(isinstance(request.result(), EngineError) for request in requests)
    assert all(process.returncode.done() for process in processes.processes)
    assert len(processes.processes) == 2

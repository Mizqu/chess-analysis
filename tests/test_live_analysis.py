"""Live analysis. Tests marked `engine` run the real Stockfish, the others a substitute."""

import logging
import os
import signal
import threading
import time
from pathlib import Path

import chess
import pytest
from engine_substitute import info, processes  # noqa: F401  (the fixture)

from chess_analysis.config import EngineConfig
from chess_analysis.engine import Engine
from chess_analysis.live_analysis import LiveAnalysis

WAIT_SECONDS = 10

AFTER_E4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
AFTER_D4 = "rnbqkbnr/pppppppp/8/8/3P4/8/PPP1PPPP/RNBQKBNR b KQkq - 0 1"
CHECKMATE_BY_WHITE = "R5k1/5ppp/8/8/8/8/5PPP/6K1 b - - 0 1"
CHECKMATE_BY_BLACK = "6k1/5ppp/8/8/8/8/5PPP/r5K1 w - - 0 1"
STALEMATE = "7k/5Q2/6K1/8/8/8/8/8 b - - 0 1"
TWO_LEGAL_MOVES = "k7/8/8/8/8/8/8/K6r w - - 0 1"


def settings(path: Path, **change) -> EngineConfig:
    values = {
        "path": str(path),
        "live": {"threads": 1, "hash_mb": 16},
        "background": {"threads": 1, "hash_mb": 16, "processes": 1},
        "build_depth": 8,
        "analysis_depth": 8,
        "analysis_lines": 3,
        "prepare_games_in_progress": True,
    }
    return EngineConfig(**(values | change))


@pytest.fixture
def engine_file(tmp_path) -> Path:
    """Stands for the Stockfish executable where a substitute answers for it."""
    path = tmp_path / "stockfish.exe"
    path.write_bytes(b"")
    return path


@pytest.fixture
def make_live():
    made: list[LiveAnalysis] = []

    def make(path: Path, **change) -> LiveAnalysis:
        live = LiveAnalysis(settings(path, **change))
        made.append(live)
        return live

    yield make
    for live in made:
        live.close()


@pytest.fixture
def live(make_live, engine_file, processes) -> LiveAnalysis:
    return make_live(engine_file)


def wait_for(condition, what: str = "the condition did not come true") -> None:
    deadline = time.monotonic() + WAIT_SECONDS
    while not condition():
        assert time.monotonic() < deadline, what
        time.sleep(0.005)


def analysing_threads() -> int:
    return sum(thread.name == "live-analysis" for thread in threading.enumerate())


def start(live: LiveAnalysis, fen: str = AFTER_E4, lines: int = 1, depth: int | None = 20):
    return live.start(chess.Board(fen), lines=lines, depth=depth, notify=lambda: None)


def shown(search) -> tuple[int, list[str]] | None:
    """The depth and the lines, as UCI, that the search shows."""
    analysis = search.state().analysis
    if analysis is None:
        return None
    return analysis.depth, [" ".join(move.uci() for move in line.moves) for line in analysis.lines]


def depth_of(search) -> int:
    analysis = search.state().analysis
    return 0 if analysis is None else analysis.depth


def ended(search) -> str | None:
    return search.state().ending


def test_each_complete_report_deepens_the_result(live, processes):
    search = start(live, lines=2)
    engine_search = processes.next_search()

    engine_search.report(1, ("e7e5", 30), ("c7c5", 40))
    wait_for(lambda: depth_of(search) == 1)
    engine_search.report(2, ("c7c5 g1f3", 25), ("e7e5", 35))
    wait_for(lambda: depth_of(search) == 2)

    assert shown(search) == (2, ["c7c5 g1f3", "e7e5"])
    assert [line.score.white().score() for line in search.state().analysis.lines] == [25, 35]
    assert ended(search) is None

    engine_search.end()

    wait_for(lambda: ended(search) == "completed")
    assert shown(search) == (2, ["c7c5 g1f3", "e7e5"])


@pytest.mark.parametrize(
    "unfinished",
    [
        [info(2, 1, "c7c5", 25)],
        [info(2, 1, "c7c5", 25), info(1, 2, "e7e5", 40)],
        [info(2, 1, "c7c5", 25) | {"lowerbound": True}, info(2, 2, "e7e5", 40)],
        [info(2, 1, "c7c5", 25), info(2, 2, "e7e5", 40) | {"upperbound": True}],
        [info(2, 2, "e7e5", 40)],
    ],
    ids=["one line of two", "two depths", "lower bound", "upper bound", "no first line"],
)
def test_a_report_that_is_not_complete_and_exact_changes_nothing(live, processes, unfinished):
    search = start(live, lines=2)
    engine_search = processes.next_search()
    engine_search.report(1, ("e7e5", 30), ("c7c5", 40))
    for line in unfinished:
        engine_search.post(line)
    # Progress without a line, as the engine sends while it searches.
    engine_search.post({"depth": 2, "currmovenumber": 3})

    engine_search.end()

    wait_for(lambda: ended(search) == "completed")
    assert shown(search) == (1, ["e7e5", "c7c5"])


def test_the_listener_is_told_of_every_change(live, processes):
    told: list[None] = []
    search = live.start(chess.Board(AFTER_E4), lines=1, depth=20, notify=lambda: told.append(None))
    engine_search = processes.next_search()

    engine_search.report(1, ("e7e5", 30))
    wait_for(lambda: len(told) == 1)
    engine_search.report(2, ("c7c5", 25))
    wait_for(lambda: len(told) == 2)
    engine_search.end()

    wait_for(lambda: len(told) == 3)
    assert ended(search) == "completed"


@pytest.mark.parametrize(
    ("depth", "limit"), [(8, 8), (30, 30), (None, None)], ids=["8", "30", "unlimited"]
)
def test_the_engine_searches_the_position_to_the_requested_depth(live, processes, depth, limit):
    board = chess.Board()
    board.push_san("e4")

    live.start(board, lines=3, depth=depth, notify=lambda: None)
    engine_search = processes.next_search()

    assert engine_search.board.fen() == board.fen()
    # The moves reach the engine, so that it sees repetitions.
    assert engine_search.board.move_stack == board.move_stack
    assert engine_search.count == 3
    assert (engine_search.limit and engine_search.limit.depth) == limit


def test_no_more_lines_are_asked_for_than_there_are_legal_moves(live, processes):
    search = start(live, TWO_LEGAL_MOVES, lines=10)
    engine_search = processes.next_search()

    engine_search.report(1, ("a1b2", 0), ("a1a2", 0))

    wait_for(lambda: depth_of(search) == 1)
    assert engine_search.count == 2


def test_the_live_settings_configure_the_process_that_starts_with_the_first_search(
    make_live, engine_file, processes
):
    live = make_live(engine_file, live={"threads": 3, "hash_mb": 48})
    assert processes.processes == []

    start(live)
    processes.next_search()

    assert processes.processes[0].options == {"Threads": 3, "Hash": 48}


@pytest.mark.parametrize(
    "phase", ["initialization_seconds", "startup_seconds"], ids=["uci", "first search"]
)
def test_a_process_slower_to_start_than_the_limit_of_the_library_still_searches(
    live, processes, phase
):
    # A cold start under load: python-chess alone gives up after 10 seconds.
    setattr(processes, phase, 11)
    search = start(live)
    engine_search = processes.next_search()

    engine_search.report(1, ("e7e5", 30))
    engine_search.end()

    wait_for(lambda: ended(search) == "completed")
    assert shown(search) == (1, ["e7e5"])


def test_one_process_serves_consecutive_searches(live, processes):
    start(live, AFTER_E4)
    processes.next_search()

    start(live, AFTER_D4)
    processes.next_search()

    assert len(processes.processes) == 1


def test_a_new_request_stops_the_running_search_and_starts_its_own(live, processes):
    first = start(live, AFTER_E4)
    running = processes.next_search()

    second = start(live, AFTER_D4)

    assert running.stopped.wait(WAIT_SECONDS)
    assert ended(first) == "superseded"
    following = processes.next_search()
    assert following.board.fen() == AFTER_D4
    assert ended(second) is None


def test_a_late_result_of_a_stopped_search_reaches_nobody(live, processes):
    processes.end_when_stopped = False
    first = start(live, AFTER_E4)
    running = processes.next_search()
    running.report(5, ("e7e5", 30))
    wait_for(lambda: depth_of(first) == 5)

    second = start(live, AFTER_D4)
    assert running.stopped.wait(WAIT_SECONDS)
    running.report(6, ("c7c5", 20))
    time.sleep(0.1)
    # The next search waits for the end of the stopped one.
    assert processes.searches.empty()
    assert second.state().analysis is None
    running.end()
    following = processes.next_search()

    assert shown(first) == (5, ["e7e5"])
    assert ended(first) == "superseded"
    assert second.state().analysis is None
    following.report(1, ("g8f6", 15))
    wait_for(lambda: depth_of(second) == 1)
    assert shown(second) == (1, ["g8f6"])
    # Nothing late was remembered either.
    assert shown(start(live, AFTER_E4)) == (5, ["e7e5"])


def test_of_the_requests_that_arrive_while_a_search_stops_only_the_latest_is_searched(
    live, processes
):
    processes.end_when_stopped = False
    start(live, AFTER_E4)
    running = processes.next_search()
    skipped = start(live, AFTER_D4)
    latest = start(live, TWO_LEGAL_MOVES)
    assert running.stopped.wait(WAIT_SECONDS)

    running.end()

    following = processes.next_search()
    assert following.board.fen() == TWO_LEGAL_MOVES
    assert ended(skipped) == "superseded"
    assert ended(latest) is None
    time.sleep(0.1)
    assert processes.searches.empty()
    assert len(processes.processes[0].searches) == 2


def test_a_position_seen_before_shows_its_deepest_result_at_once(live, processes):
    first = start(live, AFTER_E4)
    engine_search = processes.next_search()
    engine_search.report(7, ("e7e5", 30))
    wait_for(lambda: depth_of(first) == 7)
    start(live, AFTER_D4)
    processes.next_search()

    again = start(live, AFTER_E4)

    assert shown(again) == (7, ["e7e5"])
    # It is searched from the start again; only a deeper result replaces the shown one.
    fresh = processes.next_search()
    fresh.report(1, ("a7a6", 90))
    fresh.report(7, ("a7a5", 80))
    fresh.report(8, ("c7c5", 20))
    wait_for(lambda: depth_of(again) == 8)
    assert shown(again) == (8, ["c7c5"])
    assert shown(start(live, AFTER_E4)) == (8, ["c7c5"])


def test_the_latest_of_the_deepest_results_is_remembered(live, processes):
    for moves in ("e7e5", "c7c5"):
        search = start(live, AFTER_E4)
        engine_search = processes.next_search()
        engine_search.report(7, (moves, 30))
        engine_search.end()
        wait_for(lambda: ended(search) == "completed")

    assert shown(start(live, AFTER_E4)) == (7, ["c7c5"])


def test_a_shallower_search_does_not_replace_the_remembered_result(live, processes):
    for depth, moves in ((9, "e7e5"), (3, "c7c5")):
        search = start(live, AFTER_E4)
        engine_search = processes.next_search()
        engine_search.report(depth, (moves, 30))
        engine_search.end()
        wait_for(lambda: ended(search) == "completed")

    assert shown(start(live, AFTER_E4)) == (9, ["e7e5"])


def test_the_move_number_does_not_make_a_position_new(live, processes):
    first = start(live, AFTER_E4)
    engine_search = processes.next_search()
    engine_search.report(7, ("e7e5", 30))
    wait_for(lambda: depth_of(first) == 7)

    assert shown(start(live, AFTER_E4.replace(" 0 1", " 0 9"))) == (7, ["e7e5"])


@pytest.mark.parametrize(
    ("fen", "lines"), [(AFTER_D4, 1), (AFTER_E4, 2)], ids=["position", "number of lines"]
)
def test_a_result_is_remembered_for_its_position_and_number_of_lines(
    live, processes, fen, lines
):
    first = start(live, AFTER_E4)
    engine_search = processes.next_search()
    engine_search.report(7, ("e7e5", 30))
    wait_for(lambda: depth_of(first) == 7)

    assert start(live, fen, lines=lines).state().analysis is None


@pytest.mark.parametrize(
    ("fen", "result"),
    [(CHECKMATE_BY_WHITE, "1-0"), (CHECKMATE_BY_BLACK, "0-1"), (STALEMATE, "1/2-1/2")],
    ids=["white mated", "black mated", "stalemate"],
)
def test_a_finished_position_gives_its_result_without_an_engine(live, processes, fen, result):
    search = start(live, fen)

    state = search.state()

    assert (state.ending, state.result, state.analysis) == ("game_over", result, None)
    assert processes.processes == []


def test_a_finished_position_stops_the_running_search(live, processes):
    first = start(live, AFTER_E4)
    running = processes.next_search()

    start(live, STALEMATE)

    assert running.stopped.wait(WAIT_SECONDS)
    assert ended(first) == "superseded"


def test_abandoning_a_search_stops_the_engine_and_keeps_the_process(live, processes):
    search = start(live)
    running = processes.next_search()

    search.abandon()

    assert running.stopped.wait(WAIT_SECONDS)
    assert ended(search) == "abandoned"
    start(live, AFTER_D4)
    processes.next_search()
    assert len(processes.processes) == 1


def test_abandoning_a_superseded_search_leaves_the_current_one_alone(live, processes):
    first = start(live, AFTER_E4)
    processes.next_search()
    second = start(live, AFTER_D4)
    following = processes.next_search()

    first.abandon()
    time.sleep(0.1)

    assert not following.stopped.is_set()
    assert ended(second) is None
    assert ended(first) == "superseded"


def test_a_failed_engine_ends_the_search_and_the_next_one_starts_it_again(live, processes):
    search = start(live)
    processes.next_search()

    processes.processes[0].die()

    wait_for(lambda: ended(search) == "failed")
    assert "Silnik" in search.state().error
    following = start(live, AFTER_D4)
    processes.next_search().report(1, ("g8f6", 15))
    wait_for(lambda: depth_of(following) == 1)
    assert len(processes.processes) == 2


def test_a_process_that_died_between_two_searches_is_replaced(live, processes):
    search = start(live)
    processes.next_search().end()
    wait_for(lambda: ended(search) == "completed")
    processes.processes[0].die()

    start(live, AFTER_D4)
    processes.next_search()

    assert len(processes.processes) == 2


def test_a_program_that_is_not_an_engine_fails_with_its_path(make_live, engine_file):
    search = start(make_live(engine_file))

    wait_for(lambda: ended(search) == "failed")
    assert str(engine_file) in search.state().error


def test_closing_stops_the_search_the_process_and_the_thread(live, processes):
    search = start(live)
    running = processes.next_search()
    assert analysing_threads() == 1

    live.close()

    assert running.ended.is_set()
    assert processes.processes[0].returncode.done()
    assert analysing_threads() == 0
    assert ended(search) == "failed"


def test_a_closed_analysis_starts_no_process(live, processes):
    live.close()

    search = start(live)

    assert ended(search) == "failed"
    assert processes.processes == []
    live.close()


@pytest.mark.engine
def test_the_depth_grows_to_the_requested_one(make_live, stockfish_path):
    live = make_live(stockfish_path)
    board = chess.Board(AFTER_E4)
    depths: list[int] = []
    started: list = []

    def notify() -> None:
        if started and started[0].state().analysis is not None:
            depths.append(started[0].state().analysis.depth)

    search = live.start(board, lines=3, depth=16, notify=notify)
    started.append(search)

    wait_for(lambda: ended(search) is not None)

    assert ended(search) == "completed"
    assert depths == sorted(depths)
    assert len(set(depths)) > 3
    analysis = search.state().analysis
    assert analysis.depth == 16
    assert len({line.move for line in analysis.lines}) == 3
    for line in analysis.lines:
        replay = board.copy()
        for move in line.moves:
            assert replay.is_legal(move)
            replay.push(move)


@pytest.mark.engine
def test_scores_of_a_live_analysis_read_from_white(make_live, stockfish_path):
    without_white_queen = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNB1KBNR b KQkq - 0 1"
    search = start(make_live(stockfish_path), without_white_queen, depth=8)

    wait_for(lambda: ended(search) == "completed")

    assert search.state().analysis.lines[0].score.white().score() < -300


@pytest.mark.engine
def test_a_real_search_without_a_limit_is_stopped_by_the_next_one_within_a_tenth_of_a_second(
    make_live, stockfish_path, engine_processes, caplog
):
    live = make_live(stockfish_path)
    first = start(live, AFTER_E4, lines=3, depth=None)
    wait_for(lambda: depth_of(first) >= 10)

    with caplog.at_level(logging.DEBUG, logger="chess.engine"):
        asked = time.time()
        second = start(live, AFTER_D4, lines=3, depth=None)
        wait_for(lambda: depth_of(second) >= 1)

    best_move = next(
        record for record in caplog.records if " >> bestmove" in record.getMessage()
    )
    assert best_move.created - asked < 0.1
    assert ended(first) == "superseded"
    assert len(engine_processes) == 1
    reached = depth_of(first)
    time.sleep(0.2)
    assert depth_of(first) == reached
    wait_for(lambda: depth_of(second) >= 12)
    assert second.state().analysis.lines[0].moves[0] in chess.Board(AFTER_D4).legal_moves


@pytest.mark.engine
@pytest.mark.parametrize("fen", [CHECKMATE_BY_WHITE, STALEMATE], ids=["mate", "stalemate"])
def test_a_finished_position_starts_no_real_engine(
    make_live, stockfish_path, engine_processes, fen
):
    search = start(make_live(stockfish_path), fen)

    assert ended(search) == "game_over"
    time.sleep(0.2)
    assert engine_processes == []


def kill(process) -> None:
    os.kill(process.transport.get_pid(), signal.SIGTERM)
    process.returncode.result(timeout=WAIT_SECONDS)


@pytest.mark.engine
def test_a_crash_of_either_process_leaves_the_other_one_working(
    make_live, stockfish_path, engine_processes, tmp_path
):
    live = make_live(stockfish_path)
    background = Engine(settings(stockfish_path), tmp_path / "data")
    try:
        first = start(live, AFTER_E4, depth=None)
        wait_for(lambda: depth_of(first) >= 5)
        background.analyse(chess.Board(), 8, 1)
        live_process, background_process = engine_processes

        kill(live_process)

        wait_for(lambda: ended(first) == "failed")
        assert len(background.analyse(chess.Board(AFTER_D4), 8, 2).lines) == 2
        assert len(engine_processes) == 2
        second = start(live, AFTER_D4, depth=None)
        wait_for(lambda: depth_of(second) >= 5)
        assert len(engine_processes) == 3

        kill(background_process)

        assert len(background.analyse(chess.Board(AFTER_E4), 8, 3).lines) == 3
        reached = depth_of(second)
        wait_for(lambda: depth_of(second) > reached)
        assert ended(second) is None
        assert len(engine_processes) == 4
    finally:
        background.close()


@pytest.mark.engine
def test_closing_ends_a_real_search_and_its_process(
    make_live, stockfish_path, engine_processes
):
    live = make_live(stockfish_path)
    search = start(live, depth=None)
    wait_for(lambda: depth_of(search) >= 5)

    live.close()

    assert engine_processes[0].returncode.done()
    assert analysing_threads() == 0
    assert ended(search) == "failed"

"""The category of the move that leads to the analysed position (specification 4.5).

The routes run behind a real server. The engine and the masters database are played
by substitutes, except in the tests marked `engine`, which run the real Stockfish.
"""

import time

import chess
import httpx
import pytest
from engine_substitute import processes  # noqa: F401  (the fixture)
from masters_substitute import Masters
from served_app import events_of, serve, wait_for  # noqa: F401  (a fixture)

# `classification.min_depth` of the configuration of the tests.
MIN_DEPTH = 14
INITIAL = chess.Board().epd()
# Fool's mate: White is mated.
MATED = "f2f3,e7e5,g2g4,d8h4"
AFTER_E4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"


@pytest.fixture
def masters() -> Masters:
    """A masters database without games, so that no move is a book move."""
    return Masters()


@pytest.fixture
def start(serve, config_data, monkeypatch):
    """The application over the masters substitute."""
    monkeypatch.setenv("LICHESS_TOKEN", "not-a-real-token")
    config_data["explorer"]["request_interval_seconds"] = 0.001

    def run(database: Masters) -> httpx.Client:
        return serve(explorer_transport=httpx.MockTransport(database))

    return run


@pytest.fixture
def client(start, masters, processes):
    yield start(masters)
    # Lets an answer that a failed test left waiting go.
    masters.open.set()


def live(client, moves: str = "", lines: int = 1, depth: int = 20, **extra):
    parameters = {"moves": moves, "lines": lines, "depth": depth} | extra
    return client.stream("GET", "/api/live", params=parameters)


def events(response):
    assert response.status_code == 200
    return events_of(response.iter_lines())


def board_after(moves: str) -> chess.Board:
    board = chess.Board()
    for uci in moves.split(",") if moves else []:
        board.push_uci(uci)
    return board


def searched(search) -> list[str]:
    return [move.uci() for move in search.board.move_stack]


def answer(search, line: str, centipawns: int, depth: int = MIN_DEPTH) -> None:
    """One result of a search of one line, which then ends."""
    search.report(depth, (line, centipawns))
    search.end()


def analyse(client, processes, depth: int = MIN_DEPTH, **position) -> None:
    """Analyse a position that no move to judge led to, to `depth`."""
    with live(client, depth=depth, **position) as response:
        stream = events(response)
        answer(processes.next_search(), "d7d5" if "fen" in position else "d2d4", 30, depth)
        list(stream)


def answer_two_lines(search, *lines: tuple[str, int], depth: int = MIN_DEPTH) -> None:
    """One result of a search of several lines, which then ends."""
    search.report(depth, *lines)
    search.end()


def asked(search) -> tuple[list[str], int | None, int]:
    """The moves to the searched position, the depth and the number of lines."""
    depth = None if search.limit is None else search.limit.depth
    return searched(search), depth, search.count


def classification(ply: int, category: str, loss: float, book_unknown: bool = False):
    data = {
        "ply": ply,
        "category": category,
        "loss": pytest.approx(loss, abs=1e-4),
        "book_unknown": book_unknown,
    }
    return ("classification", data)


def summary(sent) -> list[tuple]:
    """The names of the events, with the depth of results and the category of moves."""
    told = {"analysis": "depth", "classification": "category", "done": "reason"}
    return [(name, data.get(told.get(name))) for name, data in sent]


# ---------- The position before the move ----------


def test_the_position_before_the_move_is_analysed_first_to_the_minimum_depth(
    client, processes
):
    with live(client, "e2e4,e7e5", lines=3, depth=20) as response:
        stream = events(response)
        previous = processes.next_search()
        assert (searched(previous), previous.limit.depth, previous.count) == (
            ["e2e4"],
            MIN_DEPTH,
            1,
        )
        answer(previous, "c7c5", 20)
        shown = processes.next_search()
        assert (searched(shown), shown.limit.depth, shown.count) == (
            ["e2e4", "e7e5"],
            20,
            3,
        )
        shown.report(1, ("g1f3", 30), ("f1c4", 20), ("b1c3", 10))
        name, data = next(stream)

    # Nothing of the position before the move is sent.
    assert (name, data["fen"], data["depth"]) == (
        "analysis",
        board_after("e2e4,e7e5").fen(),
        1,
    )


def test_a_remembered_analysis_of_the_position_before_the_move_is_not_repeated(
    client, processes
):
    analyse(client, processes)

    with live(client, "e2e4", lines=3):
        search = processes.next_search()

    assert searched(search) == ["e2e4"]


def test_a_shallow_analysis_of_the_position_before_the_move_is_deepened(client, processes):
    analyse(client, processes, depth=MIN_DEPTH - 1)

    with live(client, "e2e4"):
        search = processes.next_search()

    assert (searched(search), search.limit.depth) == ([], MIN_DEPTH)


def test_a_new_request_stops_the_search_of_the_position_before_the_move(client, processes):
    with live(client, "e2e4") as earlier:
        old = events(earlier)
        previous = processes.next_search()
        with live(client):
            following = processes.next_search()
            ending = list(old)

    assert previous.stopped.is_set()
    assert searched(following) == []
    assert summary(ending) == [("done", "superseded")]


def test_an_engine_failure_before_the_shown_position_is_reported(client, processes):
    with live(client, "e2e4") as response:
        stream = events(response)
        processes.next_search().fail()
        sent = list(stream)

    assert [name for name, _ in sent] == ["error"]


def test_no_move_leads_to_the_first_position_of_a_board(client, processes):
    with live(client, depth=MIN_DEPTH) as response:
        stream = events(response)
        answer(processes.next_search(), "d2d4", 30)
        sent = list(stream)

    assert summary(sent) == [("analysis", MIN_DEPTH), ("done", "completed")]
    assert processes.searches.empty()


# ---------- The events and their order ----------


def test_the_category_follows_the_first_result_that_is_deep_enough(client, processes):
    with live(client, "e2e4") as response:
        stream = events(response)
        answer(processes.next_search(), "d2d4", 30)
        shown = processes.next_search()
        shown.report(MIN_DEPTH - 1, ("e7e5", 30))
        shallow = next(stream)
        shown.report(MIN_DEPTH, ("e7e5", 30))
        deep = [next(stream), next(stream)]
        shown.end()
        rest = list(stream)

    assert summary([shallow]) == [("analysis", MIN_DEPTH - 1)]
    assert summary(deep[:1]) == [("analysis", MIN_DEPTH)]
    # The move keeps the evaluation of the best one, so nothing is lost.
    assert deep[1] == classification(1, "excellent", 0.0)
    assert summary(rest) == [("done", "completed")]


def test_the_category_changes_as_the_analysis_deepens(client, processes):
    with live(client, "e2e4") as response:
        stream = events(response)
        answer(processes.next_search(), "d2d4", 30)
        shown = processes.next_search()
        shown.report(14, ("e7e5", 30))
        first = [next(stream), next(stream)]
        shown.report(15, ("e7e5", -300))
        second = [next(stream), next(stream)]
        # The same evaluation again judges the move as before.
        shown.report(16, ("e7e5", -300))
        third = next(stream)
        shown.end()
        rest = list(stream)

    assert first[1] == classification(1, "excellent", 0.0)
    # 1 / (1 + exp(-0.00368208 * cp)) falls from 0.52759 to 0.24887.
    assert second[1] == classification(1, "mistake", 0.27872)
    assert summary([third]) == [("analysis", 16)]
    assert summary(rest) == [("done", "completed")]


def test_the_category_of_the_deepest_result_comes_before_the_end(client, processes):
    with live(client, "e2e4") as response:
        stream = events(response)
        answer(processes.next_search(), "d2d4", 30)
        shown = processes.next_search()
        shown.report(14, ("e7e5", 30))
        next(stream)
        next(stream)
        # Faster than the results are sent.
        shown.report(15, ("e7e5", -20))
        shown.report(16, ("e7e5", -300))
        shown.end()
        rest = list(stream)

    assert summary(rest) == [
        ("analysis", 16),
        ("classification", "mistake"),
        ("done", "completed"),
    ]


def test_a_search_without_a_limit_judges_the_move_too(client, processes):
    with live(client, "e2e4", depth=0) as response:
        stream = events(response)
        answer(processes.next_search(), "d2d4", 30)
        shown = processes.next_search()
        assert shown.limit is None
        shown.report(MIN_DEPTH, ("e7e5", 30))

        sent = [next(stream), next(stream)]

    assert sent[1] == classification(1, "excellent", 0.0)


def test_a_requested_depth_below_the_minimum_still_gives_the_category(client, processes):
    with live(client, "e2e4", depth=10) as response:
        stream = events(response)
        answer(processes.next_search(), "d2d4", 30)
        shown = processes.next_search()
        assert shown.limit.depth == MIN_DEPTH
        shown.report(10, ("e7e5", 30))
        first = next(stream)
        shown.report(12, ("e7e5", 40))
        shown.report(MIN_DEPTH, ("e7e5", -300))
        shown.end()
        rest = list(stream)

    assert summary([first, *rest]) == [
        ("analysis", 10),
        ("classification", "mistake"),
        ("done", "completed"),
    ]


def test_a_position_visited_again_gives_the_category_at_once(client, processes):
    with live(client, "e2e4") as response:
        stream = events(response)
        answer(processes.next_search(), "d2d4", 30)
        answer(processes.next_search(), "e7e5", -300)
        list(stream)

    with live(client, "e2e4") as response:
        again = events(response)
        # Nothing has been reported by the new search.
        sent = [next(again), next(again)]

    assert summary(sent) == [("analysis", MIN_DEPTH), ("classification", "mistake")]


@pytest.mark.parametrize(
    ("analysed_before", "category"),
    [
        # White's move lost expected result, so Black's missed chance is a miss.
        (MIN_DEPTH, "miss"),
        # Without an analysis that deep, that move does not count as a mistake.
        (MIN_DEPTH - 1, "mistake"),
        (None, "mistake"),
    ],
    ids=["deep enough", "too shallow", "not analysed"],
)
def test_the_opponent_s_mistake_counts_when_its_position_was_analysed(
    client, processes, analysed_before, category
):
    if analysed_before is not None:
        # The initial position: White to move and slightly better.
        analyse(client, processes, depth=analysed_before)
    # The position after 1. e4, where the advantage is Black's.
    with live(client, depth=MIN_DEPTH, fen=AFTER_E4) as response:
        stream = events(response)
        answer(processes.next_search(), "d7d5", -300)
        list(stream)

    # Black gives the advantage back, without losing material.
    with live(client, "e2e4,e7e5") as response:
        stream = events(response)
        answer(processes.next_search(), "g1f3", 0)
        sent = list(stream)

    [judged] = [data for name, data in sent if name == "classification"]
    assert (judged["ply"], judged["category"]) == (2, category)


# ---------- The analysis with two lines ----------

# 1. e4 as the engine's move, and a second best move that loses 0.30 against it.
E4_IS_BEST = ("e2e4", 30)
ONLY_E4_IS_GOOD = (E4_IS_BEST, ("d2d4", -300))
# 5. Nxe5 leaves the queen to the bishop on g4.
LEGAL = "e2e4,e7e5,g1f3,d7d6,f1c4,c8g4,b1c3,g7g6,f3e5"


def test_the_category_of_the_engine_s_move_waits_for_two_lines_of_the_position_before(
    client, processes
):
    with live(client, "e2e4", depth=20) as response:
        stream = events(response)
        answer(processes.next_search(), *E4_IS_BEST)
        shown = processes.next_search()
        shown.report(MIN_DEPTH, ("e7e5", 30))
        first = next(stream)
        second = processes.next_search()
        assert shown.stopped.is_set()
        assert asked(second) == ([], MIN_DEPTH, 2)
        answer_two_lines(second, *ONLY_E4_IS_GOOD)
        judged = next(stream)
        # The shown position is searched on to the requested depth.
        resumed = processes.next_search()
        assert asked(resumed) == (["e2e4"], 20, 1)
        # The search starts from the beginning: only a deeper result is news.
        resumed.report(1, ("c7c5", 90))
        resumed.report(20, ("e7e5", 30))
        resumed.end()
        rest = list(stream)

    assert summary([first, judged, *rest]) == [
        ("analysis", MIN_DEPTH),
        ("classification", "great"),
        ("analysis", 20),
        ("done", "completed"),
    ]
    assert judged == classification(1, "great", 0.0)
    assert processes.searches.empty()


def test_a_search_without_a_limit_goes_on_after_the_second_line(client, processes):
    with live(client, "e2e4", depth=0) as response:
        stream = events(response)
        answer(processes.next_search(), *E4_IS_BEST)
        processes.next_search().report(MIN_DEPTH, ("e7e5", 30))
        answer_two_lines(processes.next_search(), *ONLY_E4_IS_GOOD)
        resumed = processes.next_search()
        sent = [next(stream), next(stream)]

    assert resumed.limit is None
    assert summary(sent) == [("analysis", MIN_DEPTH), ("classification", "great")]


def test_a_search_that_has_reached_its_depth_is_not_repeated_after_the_second_line(
    client, processes
):
    with live(client, "e2e4", depth=MIN_DEPTH) as response:
        stream = events(response)
        answer(processes.next_search(), *E4_IS_BEST)
        answer(processes.next_search(), "e7e5", 30)
        # The second best move is about as good: the best one is no more than that.
        answer_two_lines(processes.next_search(), E4_IS_BEST, ("d2d4", 20))
        sent = list(stream)

    assert summary(sent) == [
        ("analysis", MIN_DEPTH),
        ("classification", "best"),
        ("done", "completed"),
    ]
    assert processes.searches.empty()


def test_a_sacrifice_of_the_engine_s_move_is_brilliant_on_the_board(client, processes):
    with live(client, LEGAL, depth=MIN_DEPTH) as response:
        stream = events(response)
        answer(processes.next_search(), "f3e5", 50)
        answer(processes.next_search(), "g4d1", 50)
        second = processes.next_search()
        assert asked(second) == (LEGAL.split(",")[:-1], MIN_DEPTH, 2)
        answer_two_lines(second, ("f3e5", 50), ("h2h3", 40))
        sent = list(stream)

    [judged] = [data for name, data in sent if name == "classification"]
    assert (judged["ply"], judged["category"]) == (9, "brilliant")


def test_a_move_other_than_the_engine_s_gets_no_second_line(client, processes):
    with live(client, "e2e4", depth=MIN_DEPTH) as response:
        stream = events(response)
        answer(processes.next_search(), "d2d4", 30)
        answer(processes.next_search(), "e7e5", 30)
        sent = list(stream)

    assert summary(sent)[-1] == ("done", "completed")
    assert processes.searches.empty()


def test_a_book_move_gets_no_second_line(client, masters, processes):
    masters.add("", e4=1000)

    with live(client, "e2e4", depth=MIN_DEPTH) as response:
        stream = events(response)
        answer(processes.next_search(), *E4_IS_BEST)
        answer(processes.next_search(), "e7e5", 30)
        sent = list(stream)

    assert summary(sent) == [
        ("analysis", MIN_DEPTH),
        ("classification", "book"),
        ("done", "completed"),
    ]
    assert processes.searches.empty()


def test_the_second_line_waits_for_the_masters_database_while_the_analysis_goes_on(
    client, masters, processes
):
    masters.open.clear()

    with live(client, "e2e4", depth=0) as response:
        stream = events(response)
        answer(processes.next_search(), *E4_IS_BEST)
        shown = processes.next_search()
        shown.report(MIN_DEPTH, ("e7e5", 30))
        first = next(stream)
        shown.report(MIN_DEPTH + 1, ("e7e5", 30))
        deeper = next(stream)
        assert not shown.stopped.is_set()
        assert processes.searches.empty()
        masters.open.set()
        second = processes.next_search()
        assert shown.stopped.is_set()
        answer_two_lines(second, *ONLY_E4_IS_GOOD)
        judged = next(stream)

    assert summary([first, deeper, judged]) == [
        ("analysis", MIN_DEPTH),
        ("analysis", MIN_DEPTH + 1),
        ("classification", "great"),
    ]


def test_a_finished_search_waits_for_the_masters_database_before_the_second_line(
    client, masters, processes
):
    masters.open.clear()

    with live(client, "e2e4", depth=MIN_DEPTH) as response:
        stream = events(response)
        answer(processes.next_search(), *E4_IS_BEST)
        answer(processes.next_search(), "e7e5", 30)
        first = next(stream)
        wait_for(lambda: masters.requests == [INITIAL])
        # Long enough for a second line or an end that does not wait.
        time.sleep(0.3)
        assert processes.searches.empty()
        masters.open.set()
        answer_two_lines(processes.next_search(), *ONLY_E4_IS_GOOD)
        rest = list(stream)

    assert summary([first, *rest]) == [
        ("analysis", MIN_DEPTH),
        ("classification", "great"),
        ("done", "completed"),
    ]


def test_a_new_request_ends_the_wait_for_the_masters_database(client, masters, processes):
    masters.open.clear()
    with live(client, "e2e4", depth=MIN_DEPTH) as earlier:
        old = events(earlier)
        answer(processes.next_search(), *E4_IS_BEST)
        answer(processes.next_search(), "e7e5", 30)
        next(old)

        with live(client):
            following = processes.next_search()
            ending = list(old)

    assert searched(following) == []
    # The requested depth had been reached.
    assert summary(ending) == [("done", "completed")]


def test_a_new_request_stops_the_second_line_and_its_late_result_reaches_nobody(
    client, processes
):
    processes.end_when_stopped = False
    with live(client, "e2e4", depth=20) as earlier:
        old = events(earlier)
        answer(processes.next_search(), *E4_IS_BEST)
        shown = processes.next_search()
        shown.report(MIN_DEPTH, ("e7e5", 30))
        first = next(old)
        wait_for(shown.stopped.is_set)
        # The second line waits for the end of the stopped search.
        assert processes.searches.empty()
        shown.end()
        second = processes.next_search()

        with live(client, "d2d4", depth=MIN_DEPTH) as later:
            new = events(later)
            wait_for(second.stopped.is_set)
            answer_two_lines(second, *ONLY_E4_IS_GOOD)
            ending = list(old)
            # The position before 1. d4 is remembered, with one line.
            answer(processes.next_search(), "d7d5", 30)
            rest = list(new)

    assert summary([first, *ending]) == [("analysis", MIN_DEPTH), ("done", "superseded")]
    assert [data["ply"] for name, data in rest if name == "classification"] == [1]

    processes.end_when_stopped = True
    with live(client, "e2e4", depth=MIN_DEPTH) as again:
        stream = events(again)
        # The late result was not remembered, so the second line is searched again,
        # at once: the analyses before and after the move are remembered.
        second = processes.next_search()
        assert asked(second) == ([], MIN_DEPTH, 2)
        answer_two_lines(second, *ONLY_E4_IS_GOOD)
        answer(processes.next_search(), "e7e5", 30)
        sent = list(stream)

    assert ("classification", "great") in summary(sent)


@pytest.mark.parametrize(
    ("lines", "depth", "searched_again"),
    [
        pytest.param(1, MIN_DEPTH + 6, True, id="one line"),
        pytest.param(2, MIN_DEPTH - 1, True, id="two shallow lines"),
        pytest.param(2, MIN_DEPTH, False, id="two lines"),
        pytest.param(3, MIN_DEPTH + 1, False, id="three lines"),
    ],
)
def test_only_a_remembered_analysis_with_two_lines_and_deep_enough_serves(
    client, processes, lines, depth, searched_again
):
    # The initial position, looked at before the move.
    remembered = [E4_IS_BEST, ("d2d4", -300), ("a2a3", -310)][:lines]
    with live(client, lines=lines, depth=depth) as response:
        stream = events(response)
        answer_two_lines(processes.next_search(), *remembered, depth=depth)
        list(stream)

    with live(client, "e2e4", depth=MIN_DEPTH) as response:
        stream = events(response)
        if depth < MIN_DEPTH:
            answer(processes.next_search(), *E4_IS_BEST)
        answer(processes.next_search(), "e7e5", 30)
        if searched_again:
            second = processes.next_search()
            assert asked(second) == ([], MIN_DEPTH, 2)
            answer_two_lines(second, *ONLY_E4_IS_GOOD)
        sent = list(stream)

    [judged] = [data for name, data in sent if name == "classification"]
    assert judged["category"] == "great"
    assert processes.searches.empty()


def test_a_move_visited_again_gets_its_category_without_a_second_line(client, processes):
    with live(client, "e2e4", depth=MIN_DEPTH) as response:
        stream = events(response)
        answer(processes.next_search(), *E4_IS_BEST)
        answer(processes.next_search(), "e7e5", 30)
        answer_two_lines(processes.next_search(), *ONLY_E4_IS_GOOD)
        list(stream)

    with live(client, "e2e4", depth=MIN_DEPTH) as response:
        stream = events(response)
        sent = [next(stream), next(stream)]
        answer(processes.next_search(), "e7e5", 30)
        rest = list(stream)

    assert summary([*sent, *rest]) == [
        ("analysis", MIN_DEPTH),
        ("classification", "great"),
        ("done", "completed"),
    ]
    assert processes.searches.empty()


def test_an_engine_failure_of_the_second_line_judges_the_move_without_it(client, processes):
    with live(client, "e2e4", depth=20) as response:
        stream = events(response)
        answer(processes.next_search(), *E4_IS_BEST)
        processes.next_search().report(MIN_DEPTH, ("e7e5", 30))
        processes.next_search().fail()
        sent = list(stream)

    assert summary(sent) == [
        ("analysis", MIN_DEPTH),
        ("classification", "best"),
        ("error", None),
    ]


# ---------- The end of a game ----------


def test_a_mating_move_is_judged_from_the_position_before_it(client, processes):
    before_the_mate = MATED.split(",")[:-1]
    with live(client, MATED) as response:
        stream = events(response)
        previous = processes.next_search()
        assert asked(previous) == (before_the_mate, MIN_DEPTH, 1)
        answer(previous, "d8h4", -500)
        second = processes.next_search()
        assert asked(second) == (before_the_mate, MIN_DEPTH, 2)
        answer_two_lines(second, ("d8h4", -500), ("a7a6", 200))
        sent = list(stream)

    assert sent == [
        # No other move comes close to the mate.
        classification(4, "great", 0.0),
        (
            "done",
            {"fen": board_after(MATED).fen(), "reason": "game_over", "result": "0-1"},
        ),
    ]
    assert processes.searches.empty()


def test_a_mate_after_a_position_analysed_with_three_lines_needs_no_search(
    client, processes
):
    with live(client, "f2f3,e7e5,g2g4", lines=3) as response:
        stream = events(response)
        answer(processes.next_search(), "a7a6", 40)
        answer_two_lines(
            processes.next_search(), ("d8h4", -500), ("a7a6", -480), ("a7a5", -470)
        )
        list(stream)

    with live(client, MATED) as response:
        sent = list(events(response))

    assert summary(sent) == [("classification", "best"), ("done", "game_over")]
    assert processes.searches.empty()


def test_an_engine_failure_of_the_second_line_keeps_the_mating_move_judged(
    client, processes
):
    with live(client, MATED) as response:
        stream = events(response)
        answer(processes.next_search(), "d8h4", -500)
        processes.next_search().fail()
        sent = list(stream)

    assert summary(sent) == [("classification", "best"), ("done", "game_over")]


def test_an_engine_failure_keeps_the_result_of_a_finished_game(client, processes):
    with live(client, MATED) as response:
        stream = events(response)
        processes.next_search().fail()
        sent = list(stream)

    assert summary(sent) == [("done", "game_over")]
    assert sent[0][1]["result"] == "0-1"


# ---------- Book moves ----------


def test_a_move_that_masters_play_is_a_book_move(client, masters, processes):
    masters.add("", e4=1000)

    with live(client, "e2e4") as response:
        stream = events(response)
        answer(processes.next_search(), "d2d4", 30)
        answer(processes.next_search(), "e7e5", -300)
        sent = list(stream)

    [judged] = [data for name, data in sent if name == "classification"]
    assert (judged["category"], judged["book_unknown"]) == ("book", False)


def test_the_analysis_goes_on_while_the_masters_database_answers(client, masters, processes):
    masters.add("", e4=1000)
    masters.open.clear()

    with live(client, "e2e4", depth=0) as response:
        stream = events(response)
        answer(processes.next_search(), "d2d4", 30)
        shown = processes.next_search()
        shown.report(MIN_DEPTH, ("e7e5", 30))
        first = next(stream)
        shown.report(MIN_DEPTH + 1, ("e7e5", 30))
        second = next(stream)
        masters.open.set()
        third = next(stream)

    assert summary([first, second, third]) == [
        ("analysis", MIN_DEPTH),
        ("analysis", MIN_DEPTH + 1),
        ("classification", "book"),
    ]


def test_a_finished_analysis_ends_after_the_answer_of_the_masters_database(
    client, masters, processes
):
    masters.add("", e4=1000)
    masters.open.clear()

    with live(client, "e2e4") as response:
        stream = events(response)
        answer(processes.next_search(), "d2d4", 30)
        answer(processes.next_search(), "e7e5", 30)
        first = next(stream)
        wait_for(lambda: masters.requests == [INITIAL])
        # Long enough for an end that does not wait.
        time.sleep(0.3)
        masters.open.set()
        rest = list(stream)

    assert summary([first, *rest]) == [
        ("analysis", MIN_DEPTH),
        ("classification", "book"),
        ("done", "completed"),
    ]


@pytest.mark.parametrize(
    "failure",
    [httpx.ConnectError("no network"), httpx.Response(500)],
    ids=["no network", "server error"],
)
def test_a_move_is_judged_without_theory_when_masters_are_not_available(
    client, masters, processes, failure
):
    masters.failures[INITIAL] = failure

    with live(client, "e2e4") as response:
        stream = events(response)
        answer(processes.next_search(), "d2d4", 30)
        answer(processes.next_search(), "e7e5", -300)
        sent = list(stream)

    [judged] = [event for event in sent if event[0] == "classification"]
    assert judged == classification(1, "mistake", 0.27872, book_unknown=True)


def test_a_board_that_starts_elsewhere_has_no_theory(client, masters, processes):
    with live(client, "e7e5", fen=AFTER_E4, depth=MIN_DEPTH) as response:
        stream = events(response)
        answer(processes.next_search(), "e7e5", 30)
        answer(processes.next_search(), "g1f3", 30)
        answer_two_lines(processes.next_search(), ("e7e5", 30), ("c7c5", 40))
        sent = list(stream)

    [judged] = [data for name, data in sent if name == "classification"]
    assert (judged["ply"], judged["category"], judged["book_unknown"]) == (1, "best", True)
    assert masters.requests == []


def test_a_superseded_stream_stops_waiting_and_its_category_reaches_no_other(
    client, masters, processes
):
    masters.add("", e4=1000)
    masters.open.clear()
    with live(client, "e2e4,e7e5") as earlier:
        old = events(earlier)
        answer(processes.next_search(), "e7e5", 30)
        answer(processes.next_search(), "g1f3", 30)
        next(old)
        wait_for(lambda: masters.requests == [INITIAL])

        with live(client, "d2d4") as later:
            new = events(later)
            ending = list(old)
            answer(processes.next_search(), "e2e4", 30)
            answer(processes.next_search(), "d7d5", 30)
            first = next(new)
            masters.open.set()
            rest = list(new)

    assert summary(ending) == [("done", "completed")]
    # 1. d4 is not among the masters' moves here.
    assert summary([first, *rest]) == [
        ("analysis", MIN_DEPTH),
        ("classification", "excellent"),
        ("done", "completed"),
    ]
    assert rest[0][1]["ply"] == 1
    # The later position takes the earlier one's place: nothing further of it is asked.
    assert masters.requests == [INITIAL]


def test_a_cached_book_move_is_judged_while_another_question_waits(
    client, masters, processes
):
    masters.add("", e4=1000)
    with live(client, "e2e4") as response:
        stream = events(response)
        answer(processes.next_search(), "d2d4", 30)
        answer(processes.next_search(), "e7e5", 30)
        list(stream)
    masters.open.clear()
    with live(client, "e2e4,e7e5") as response:
        stream = events(response)
        answer(processes.next_search(), "g1f3", 30)
        next(stream)
        wait_for(lambda: len(masters.requests) == 2)

        with live(client, "e2e4") as cached:
            again = events(cached)
            sent = [next(again), next(again)]

    assert summary(sent) == [("analysis", MIN_DEPTH), ("classification", "book")]
    assert not masters.open.is_set()


# ---------- The real Stockfish ----------


@pytest.mark.engine
@pytest.mark.parametrize(
    ("moves", "category", "live_engine"),
    [
        # 3. Qxf7+ gives the queen for a pawn.
        ("e2e4,e7e5,d1h5,b8c6,h5f7", "blunder", {}),
        # 3. h3 leaves the queen on g5, which the knight can take. With several threads
        # the engine's line after it differs from run to run, and a rare one is two
        # pawns down at the cut, which makes the move a blunder. One thread gives the
        # same line in every run.
        ("e2e4,e7e5,g1f3,d8g5,h2h3", "miss", {"threads": 1}),
        # 1... c5 with enough games of masters.
        ("e2e4,c7c5", "book", {}),
    ],
    ids=["queen given away", "hanging piece left", "theory"],
)
def test_the_real_engine_judges_a_move_within_two_seconds(
    start, masters, config_data, stockfish_path, moves, category, live_engine
):
    config_data["engine"]["path"] = str(stockfish_path)
    config_data["engine"]["live"].update(live_engine)
    masters.follow("e4 c5")
    client = start(masters)
    # The user looks at the position before the move, then makes it.
    with live(client, moves.rsplit(",", 1)[0], lines=3, depth=MIN_DEPTH) as response:
        list(events(response))

    asked = time.monotonic()
    with live(client, moves, lines=3, depth=18) as response:
        judged = []
        for name, data in events(response):
            if name == "classification":
                judged.append((time.monotonic() - asked, data))

    first_after, first = judged[0]
    assert first_after < 2
    assert (first["ply"], first["category"]) == (len(moves.split(",")), category)
    # The deeper analysis agrees.
    assert judged[-1][1]["category"] == category


@pytest.mark.engine
def test_the_real_engine_finds_a_brilliant_move_within_three_seconds(
    start, masters, config_data, stockfish_path
):
    config_data["engine"]["path"] = str(stockfish_path)
    before_the_move = LEGAL.rsplit(",", 1)[0]
    masters.follow("e4 e5 Nf3 d6 Bc4 Bg4 Nc3 g6")
    client = start(masters)
    # Looked at with one line, so that the second one has to be searched.
    with live(client, before_the_move, lines=1, depth=MIN_DEPTH) as response:
        list(events(response))

    asked_at = time.monotonic()
    with live(client, LEGAL, lines=1, depth=18) as response:
        judged = []
        sent = []
        for name, data in events(response):
            sent.append((name, data))
            if name == "classification":
                judged.append((time.monotonic() - asked_at, data))

    first_after, first = judged[0]
    assert first_after < 3
    assert (first["ply"], first["category"]) == (9, "brilliant")
    assert judged[-1][1]["category"] == "brilliant"
    assert summary(sent[-1:]) == [("done", "completed")]

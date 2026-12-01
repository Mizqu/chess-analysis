"""The analysis routes behind a real server. Tests marked `engine` run the real Stockfish."""

import threading
import time

import chess
import httpx
import pytest
from chess.engine import Cp, Mate, PovScore
from engine_substitute import info, processes  # noqa: F401  (the fixture)
from fastapi.testclient import TestClient
from repertoire_fakes import SETTINGS, Lichess
from served_app import events_of, serve, wait_for  # noqa: F401  (a fixture)

from chess_analysis.config import load_config
from chess_analysis.web.app import create_app

# Fool's mate: White is mated.
MATED = "f2f3,e7e5,g2g4,d8h4"
# Black has no legal move and is not in check.
STALEMATED = (
    "e2e3,a7a5,d1h5,a8a6,h5a5,h7h5,h2h4,a6h6,a5c7,f7f6,c7d7,e8f7,d7b7,d8d3,b7b8,d3h7,"
    "b8c8,f7g6,c8e6"
)


@pytest.fixture
def client(serve, processes):
    """The application over a substitute for the engine processes."""
    return serve()


@pytest.fixture
def real_engine(config_data, stockfish_path) -> None:
    """Makes the configuration of `serve` use the real Stockfish, frugally."""
    config_data["engine"].update(
        path=str(stockfish_path),
        live={"threads": 1, "hash_mb": 16},
        background={"threads": 1, "hash_mb": 16, "processes": 1},
    )


# No move led to these positions, so the engine has nothing but them to search.
AFTER_E4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
AFTER_D4 = "rnbqkbnr/pppppppp/8/8/3P4/8/PPP1PPPP/RNBQKBNR b KQkq - 0 1"


def query(**change) -> dict:
    return {"fen": AFTER_E4, "lines": 2, "depth": 20} | change


def live(client, **change):
    parameters = {name: value for name, value in query(**change).items() if value is not None}
    return client.stream("GET", "/api/live", params=parameters)


def events(response):
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    return events_of(response.iter_lines())


def report(search, depth: int, centipawns: int = 30) -> None:
    search.report(depth, ("e7e5 g1f3", centipawns), ("c7c5", centipawns + 10))


def answer_the_position_before(processes, best: str) -> None:
    """Answer the search of the position before the last move, which comes first."""
    search = processes.next_search()
    search.report(14, (best, 20))
    search.end()


def results_and_end(events_) -> list[tuple[str, dict]]:
    """The events of a stream without those about the last move."""
    return [event for event in events_ if event[0] != "classification"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("lines", 0),
        ("lines", 11),
        ("lines", "two"),
        ("depth", -1),
        ("depth", 1),
        ("depth", 7),
        ("depth", 31),
        ("depth", "deep"),
    ],
)
def test_a_value_outside_the_allowed_range_is_rejected(client, processes, field, value):
    response = client.get("/api/live", params=query(**{field: value}))

    assert response.status_code == 422
    assert [problem["loc"] for problem in response.json()["detail"]] == [["query", field]]
    assert processes.processes == []


@pytest.mark.parametrize("field", ["lines", "depth"])
def test_a_missing_parameter_is_rejected(client, field):
    parameters = query()
    del parameters[field]

    response = client.get("/api/live", params=parameters)

    assert response.status_code == 422
    assert [problem["loc"] for problem in response.json()["detail"]] == [["query", field]]


@pytest.mark.parametrize(
    ("moves", "named"),
    [
        ("e2e5", "'e2e5' (półruch 1)"),
        ("e2e4,e2e4", "'e2e4' (półruch 2)"),
        ("e4", "'e4' (półruch 1)"),
        ("0000", "'0000' (półruch 1)"),
        ("e2e4,", "'' (półruch 2)"),
        (MATED + ",a2a3", "'a2a3' (półruch 5)"),
    ],
    ids=["illegal", "repeated", "SAN", "null move", "empty move", "after the mate"],
)
def test_an_illegal_move_is_rejected_with_its_place(client, processes, moves, named):
    response = client.get("/api/live", params={"lines": 2, "depth": 20, "moves": moves})

    assert response.status_code == 422
    assert named in response.json()["detail"]
    assert processes.processes == []


@pytest.mark.parametrize(("depth", "limit"), [(0, None), (8, 8), (30, 30)])
def test_the_requested_depth_reaches_the_engine(client, processes, depth, limit):
    with live(client, depth=depth):
        search = processes.next_search()

    assert (search.limit and search.limit.depth) == limit


@pytest.mark.parametrize(
    ("parameters", "played"),
    [({}, []), ({"moves": ""}, []), ({"moves": "e2e4,c7c5,g1f3"}, ["e2e4", "c7c5", "g1f3"])],
    ids=["no parameter", "empty", "three moves"],
)
def test_the_position_follows_the_moves_from_the_start(client, processes, parameters, played):
    with client.stream("GET", "/api/live", params={"lines": 1, "depth": 8} | parameters):
        if played:
            answer_the_position_before(processes, "g1f3")
        search = processes.next_search()

    assert [move.uci() for move in search.board.move_stack] == played
    assert search.board.root().fen() == chess.STARTING_FEN


def test_a_stream_sends_the_analysis_and_ends_at_the_requested_depth(client, processes):
    fen = AFTER_E4
    with live(client) as response:
        stream = events(response)
        search = processes.next_search()
        report(search, 20)

        first = next(stream)
        search.end()
        rest = list(stream)

    assert first == (
        "analysis",
        {
            "fen": fen,
            "depth": 20,
            "score": {"cp": 30, "mate": None},
            # 1 / (1 + exp(-0.00368208 * 30)), study specification chapter 3.
            "white_expected_score": pytest.approx(0.52759, abs=1e-5),
            "lines": [
                {
                    "score": {"cp": 30, "mate": None},
                    "moves": [{"uci": "e7e5", "san": "e5"}, {"uci": "g1f3", "san": "Nf3"}],
                },
                {"score": {"cp": 40, "mate": None}, "moves": [{"uci": "c7c5", "san": "c5"}]},
            ],
        },
    )
    assert rest == [("done", {"fen": fen, "reason": "completed", "result": None})]


@pytest.mark.parametrize(
    ("score", "expected"),
    [
        # 1 / (1 + exp(-0.00368208 * cp)) of White, also when Black is to move.
        (Cp(0), 0.5),
        (Cp(100), 0.59102),
        (Cp(-300), 0.24887),
        # A mate counts as the whole point of the side that mates.
        (Mate(3), 1.0),
        (Mate(-2), 0.0),
    ],
    ids=["level", "White better", "Black better", "White mates", "Black mates"],
)
def test_a_result_gives_the_expected_score_of_white(client, processes, score, expected):
    with live(client, lines=1, depth=0) as response:
        processes.next_search().post(
            info(4, 1, "e7e5", 0) | {"score": PovScore(score, chess.WHITE)}
        )

        _, data = next(events(response))

    assert data["white_expected_score"] == pytest.approx(expected, abs=1e-5)


# A position that the moves of a game are not known for: White to move, one queen.
QUEEN_ENDING = "7k/8/5K2/6Q1/8/8/8/8 w - - 0 1"


@pytest.mark.parametrize(
    ("moves", "played"),
    [("", []), ("g5g4,h8h7", ["g5g4", "h8h7"])],
    ids=["the position itself", "moves from it"],
)
def test_the_moves_can_start_from_a_given_position(client, processes, moves, played):
    parameters = {"fen": QUEEN_ENDING, "moves": moves, "lines": 1, "depth": 8}
    with client.stream("GET", "/api/live", params=parameters):
        if played:
            answer_the_position_before(processes, "h8h7")
        search = processes.next_search()

    assert search.board.root().fen() == QUEEN_ENDING
    assert [move.uci() for move in search.board.move_stack] == played


def test_a_given_position_without_legal_moves_gives_its_result(client, processes):
    # Black has no legal move and is not in check.
    stalemate = "7k/8/5KQ1/8/8/8/8/8 b - - 0 1"
    parameters = {"fen": stalemate, "lines": 1, "depth": 8}
    with client.stream("GET", "/api/live", params=parameters) as response:
        [(name, data)] = list(events(response))

    assert (name, data["reason"], data["result"]) == ("done", "game_over", "1/2-1/2")
    assert processes.processes == []


@pytest.mark.parametrize(
    "fen",
    ["", "not a position", "8/8/8/8/8/8/8/8 w - - 0 1"],
    ids=["empty", "no FEN", "no kings"],
)
def test_a_start_that_is_no_position_is_rejected(client, processes, fen):
    response = client.get("/api/live", params={"fen": fen, "lines": 1, "depth": 8})

    assert response.status_code == 422
    assert "pozycja" in response.json()["detail"]
    assert processes.processes == []


def test_a_move_that_is_illegal_from_the_given_position_is_rejected(client, processes):
    parameters = {"fen": QUEEN_ENDING, "moves": "e2e4", "lines": 1, "depth": 8}
    response = client.get("/api/live", params=parameters)

    assert response.status_code == 422
    assert "'e2e4' (półruch 1)" in response.json()["detail"]


@pytest.mark.parametrize(
    ("moves", "result"),
    [(MATED, "0-1"), (STALEMATED, "1/2-1/2")],
    ids=["mate", "stalemate"],
)
def test_a_finished_position_gives_its_result_and_no_analysis(client, processes, moves, result):
    board = chess.Board()
    for uci in moves.split(","):
        board.push_uci(uci)
    before = board.copy()
    last = before.pop()
    # Not the move that was made: the engine's own move would be searched with two lines.
    best = next(move for move in before.legal_moves if move != last)

    with live(client, fen=None, moves=moves) as response:
        stream = events(response)
        # Only the position before the last move is searched.
        answer_the_position_before(processes, best.uci())
        sent = results_and_end(stream)

    assert sent == [("done", {"fen": board.fen(), "reason": "game_over", "result": result})]
    assert processes.searches.empty()


def test_a_new_request_ends_the_earlier_stream_without_further_results(client, processes):
    with live(client) as earlier:
        old = events(earlier)
        search = processes.next_search()
        report(search, 5)
        assert next(old)[1]["depth"] == 5
        # Not yet sent when the next request comes.
        report(search, 6)

        with live(client, fen=AFTER_D4, lines=1) as later:
            new = events(later)
            remaining = list(old)
            following = processes.next_search()
            following.report(3, ("g8f6", 15))
            following.end()
            answered = list(new)

    assert search.stopped.is_set()
    assert [name for name, _ in remaining] == ["done"]
    assert remaining[0][1]["reason"] == "superseded"
    assert [name for name, _ in answered] == ["analysis", "done"]
    assert answered[0][1]["lines"][0]["moves"] == [{"uci": "g8f6", "san": "Nf6"}]


def test_a_superseded_stream_ends_without_waiting_for_its_next_result_s_turn(
    client, processes
):
    with live(client, depth=0) as earlier:
        old = events(earlier)
        report(processes.next_search(), 5)
        next(old)
        # Right after a result, when the next one would have to wait.
        asked = time.monotonic()

        with live(client, fen=AFTER_D4):
            ending = next(old)
            waited = time.monotonic() - asked

    assert ending[1]["reason"] == "superseded"
    # Well under the fifth of a second between two results.
    assert waited < 0.15


def test_a_stream_sends_at_most_five_results_a_second_and_the_deepest_at_the_end(
    client, processes
):
    received: list[tuple[float, str, dict]] = []
    with live(client, depth=0) as response:
        reader = threading.Thread(
            target=lambda: received.extend(
                (time.monotonic(), *event) for event in events(response)
            ),
            daemon=True,
        )
        reader.start()
        search = processes.next_search()
        for depth in range(1, 61):
            report(search, depth)
            time.sleep(0.02)
        search.end()
        reader.join(10)

    results = [(at, data["depth"]) for at, name, data in received if name == "analysis"]
    depths = [depth for _, depth in results]
    assert depths == sorted(set(depths))
    assert depths[-1] == 60
    assert received[-1][1] == "done"
    # Far fewer than the 60 reports: one each fifth of a second, and the first one.
    assert 3 <= len(results) <= 2 + (results[-1][0] - results[0][0]) * 5


def test_the_results_of_a_stream_are_a_fifth_of_a_second_apart(client, processes):
    arrivals: list[float] = []
    with live(client, depth=0) as response:
        stream = events(response)
        search = processes.next_search()
        for depth in range(1, 5):
            report(search, depth * 2 - 1)
            next(stream)
            arrivals.append(time.monotonic())
            report(search, depth * 2)
            next(stream)
            arrivals.append(time.monotonic())

    gaps = [later - earlier for earlier, later in zip(arrivals, arrivals[1:])]
    # The clock of Windows moves in steps of 16 ms.
    assert min(gaps) >= 0.17
    assert max(gaps) < 1


def test_the_first_result_is_sent_at_once(client, processes):
    with live(client, depth=0) as response:
        stream = events(response)
        search = processes.next_search()
        asked = time.monotonic()
        report(search, 1)

        next(stream)

    assert time.monotonic() - asked < 0.15


def test_a_position_asked_for_again_gets_its_result_at_once(client, processes):
    with live(client) as response:
        stream = events(response)
        report(processes.next_search(), 9)
        first = next(stream)

    with live(client) as response:
        again = next(events(response))

    assert again == first


def test_an_engine_failure_ends_the_stream_and_the_next_request_restarts(client, processes):
    with live(client) as response:
        stream = events(response)
        processes.next_search()

        processes.processes[0].die()
        sent = list(stream)

    assert [name for name, _ in sent] == ["error"]
    assert list(sent[0][1]) == ["message"]
    assert "Silnik" in sent[0][1]["message"]
    with live(client) as response:
        report(processes.next_search(), 4)
        assert next(events(response))[0] == "analysis"
    assert len(processes.processes) == 2


def test_an_engine_that_cannot_start_is_reported_with_its_path(serve, config_data):
    with live(serve()) as response:
        [(name, data)] = list(events(response))

    assert name == "error"
    assert config_data["engine"]["path"] in data["message"]


def test_a_reader_who_leaves_stops_the_search(client, processes):
    with live(client, depth=0) as response:
        search = processes.next_search()
        report(search, 3)
        # Kept: a reader of the lines that is dropped closes the connection.
        stream = events(response)
        next(stream)
        assert not search.stopped.is_set()

    assert search.stopped.wait(5)
    assert not processes.processes[0].returncode.done()


def test_a_reader_who_leaves_before_the_first_result_stops_the_search(client, processes):
    with live(client, depth=0):
        search = processes.next_search()
        assert not search.stopped.wait(0.3)

    assert search.stopped.wait(5)


def test_the_on_demand_analysis_is_gone(client):
    body = {"fen": chess.STARTING_FEN, "depth": 12, "lines": 1}

    assert client.post("/api/analysis", json=body).status_code == 404


def test_the_starting_values_come_from_the_configuration(serve, config_data):
    config_data["engine"].update(analysis_depth=17, analysis_lines=4)

    response = serve().get("/api/analysis/defaults")

    assert response.status_code == 200
    assert response.json() == {"depth": 17, "lines": 4}


@pytest.mark.engine
def test_a_real_stream_gives_growing_depths_up_to_the_requested_one(serve, real_engine):
    with live(serve(), lines=3, depth=16) as response:
        sent = list(events(response))

    analyses = [data for name, data in sent if name == "analysis"]
    depths = [data["depth"] for data in analyses]
    assert depths == sorted(set(depths))
    assert depths[-1] == 16
    assert all(len(data["lines"]) == 3 for data in analyses)
    assert sent[-1][0] == "done"
    assert sent[-1][1]["reason"] == "completed"


@pytest.mark.engine
def test_a_real_analysis_gives_mate_from_white_s_view(serve, real_engine):
    # Black to move mates with the queen.
    with live(serve(), fen=None, moves="f2f3,e7e5,g2g4", lines=1, depth=8) as response:
        sent = results_and_end(events(response))

    final = sent[-2][1]
    assert final["score"] == {"cp": None, "mate": -1}
    assert final["lines"][0]["moves"] == [{"uci": "d8h4", "san": "Qh4#"}]


@pytest.mark.engine
def test_a_real_live_analysis_writes_nothing_to_disk(serve, real_engine, tmp_path):
    with live(serve(), depth=10) as response:
        list(events(response))

    assert not (tmp_path / "data" / "cache").exists()


@pytest.mark.engine
def test_a_build_does_not_stop_the_live_analysis(
    serve, real_engine, config_data, monkeypatch, engine_processes
):
    monkeypatch.setenv("LICHESS_TOKEN", "not-a-real-token")
    config_data["explorer"]["request_interval_seconds"] = 0.001
    config_data["repertoire"] = dict(SETTINGS)
    # Within these short main lines.
    config_data["catalog"]["position_move"] = SETTINGS["target_move"]
    config_data["engine"]["build_depth"] = 14
    lichess = Lichess()
    lichess.open.clear()
    client = serve(explorer_transport=httpx.MockTransport(lichess))

    def build_status() -> str:
        [english, _] = client.get("/api/openings").json()["openings"]
        return english["build"]["status"]

    with live(client, lines=1, depth=0) as response:
        stream = events(response)
        before = next(stream)[1]["depth"]
        client.post("/api/openings/english/build", json={"refresh": False})
        assert build_status() == "running"
        during = next(stream)[1]["depth"]
        lichess.open.set()
        wait_for(lambda: build_status() != "running")
        after = next(stream)[1]["depth"]
        deeper = next(stream)[1]["depth"]

    assert build_status() == "done"
    assert before < during < after < deeper
    # One process for the live analysis and one for the build.
    assert len(engine_processes) == 2
    assert not engine_processes[0].returncode.done()


@pytest.mark.engine
def test_stopping_the_application_stops_both_processes(
    stockfish_path, engine_processes, config_data, write_config
):
    config_data["engine"].update(
        path=str(stockfish_path),
        live={"threads": 1, "hash_mb": 16},
        background={"threads": 1, "hash_mb": 16, "processes": 1},
    )
    app = create_app(load_config(write_config(config_data)))

    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        assert client.get("/api/live", params=query(depth=8)).status_code == 200
        assert not engine_processes[0].returncode.done()

    assert engine_processes[0].returncode.done()

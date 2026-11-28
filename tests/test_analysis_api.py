"""The analysis routes. Tests marked `engine` run the real Stockfish."""

import json
import socket
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

from chess_analysis.config import load_config
from chess_analysis.engine import Analysis, AnalysisAbandoned
from chess_analysis.web.app import create_app

OWN_ADDRESS = "http://127.0.0.1:8765"
DEPTH = 8
WAIT_SECONDS = 20

BLACK_MATES_IN_ONE = "r5k1/5ppp/8/8/8/8/5PPP/6K1 b - - 0 1"
CHECKMATE = "R5k1/5ppp/8/8/8/8/5PPP/6K1 b - - 0 1"
TWO_LEGAL_MOVES = "k7/8/8/8/8/8/8/K6r w - - 0 1"
BLACK_WITHOUT_QUEEN = "rnb1kbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR b KQkq - 0 1"
AFTER_C4 = "rnbqkbnr/pppppppp/8/8/2P5/8/PP1PPPPP/RNBQKBNR b KQkq - 0 1"


def request(**change) -> dict:
    return {"fen": AFTER_C4, "depth": DEPTH, "lines": 3} | change


@pytest.fixture
def make_client(config_data, write_config):
    """A running application; its engine is the empty file of `config_data` by default."""
    opened: list[TestClient] = []

    def make(engine_path=None) -> TestClient:
        if engine_path is not None:
            config_data["engine"].update(path=str(engine_path), threads=1, hash_mb=16)
        app = create_app(load_config(write_config(config_data)))
        client = TestClient(app, base_url=OWN_ADDRESS)
        client.__enter__()
        opened.append(client)
        return client

    yield make
    for client in opened:
        client.__exit__(None, None, None)


def analyse(client: TestClient, **change):
    return client.post("/api/analysis", json=request(**change))


@pytest.mark.parametrize(
    ("field", "value"),
    [("depth", 7), ("depth", 31), ("lines", 0), ("lines", 11), ("depth", "deep"), ("fen", 1)],
)
def test_a_value_outside_the_allowed_range_is_rejected(make_client, field, value):
    response = analyse(make_client(), **{field: value})

    assert response.status_code == 422
    assert [problem["loc"] for problem in response.json()["detail"]] == [["body", field]]


@pytest.mark.parametrize("field", ["fen", "depth", "lines"])
def test_a_missing_field_is_rejected(make_client, field):
    body = request()
    del body[field]

    response = make_client().post("/api/analysis", json=body)

    assert response.status_code == 422
    assert [problem["loc"] for problem in response.json()["detail"]] == [["body", field]]


@pytest.mark.parametrize(
    "fen",
    [
        "",
        "not a position",
        "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP w KQkq - 0 1",
        "8/8/8/8/8/8/8/8 w - - 0 1",
        "4k3/8/8/8/8/8/8/4R1K1 w - - 0 1",
    ],
    ids=["empty", "text", "seven ranks", "no kings", "side not to move in check"],
)
def test_a_bad_position_is_rejected(make_client, fen):
    response = analyse(make_client(), fen=fen)

    assert response.status_code == 422
    assert "pozycja" in response.json()["detail"].lower()


@pytest.mark.parametrize("depth", [8, 30])
def test_a_finished_position_has_no_lines(make_client, depth):
    response = analyse(make_client(), fen=CHECKMATE, depth=depth)

    assert response.status_code == 200
    assert response.json() == {"fen": CHECKMATE, "depth": depth, "lines": []}


def test_an_engine_failure_is_reported(make_client, config_data):
    response = analyse(make_client())

    assert response.status_code == 503
    assert config_data["engine"]["path"] in response.json()["detail"]


@pytest.mark.engine
def test_scores_are_white_s_view_and_moves_have_both_notations(make_client, stockfish_path):
    response = analyse(make_client(stockfish_path), fen=BLACK_MATES_IN_ONE, lines=1)

    assert response.status_code == 200
    assert response.json() == {
        "fen": BLACK_MATES_IN_ONE,
        "depth": DEPTH,
        "lines": [
            {"score": {"cp": None, "mate": -1}, "moves": [{"uci": "a8a1", "san": "Ra1#"}]}
        ],
    }


@pytest.mark.engine
def test_a_centipawn_score_is_positive_when_white_stands_better(make_client, stockfish_path):
    response = analyse(make_client(stockfish_path), fen=BLACK_WITHOUT_QUEEN, lines=1)

    score = response.json()["lines"][0]["score"]
    assert score["mate"] is None
    assert score["cp"] > 300


@pytest.mark.engine
@pytest.mark.parametrize(
    ("fen", "lines", "returned"),
    [(AFTER_C4, 1, 1), (AFTER_C4, 5, 5), (TWO_LEGAL_MOVES, 10, 2)],
)
def test_the_requested_number_of_lines_is_returned(
    make_client, stockfish_path, fen, lines, returned
):
    response = analyse(make_client(stockfish_path), fen=fen, lines=lines)

    assert response.status_code == 200
    found = response.json()["lines"]
    assert len(found) == returned
    assert len({line["moves"][0]["uci"] for line in found}) == returned
    assert all(line["moves"][0]["san"] for line in found)


@pytest.mark.engine
def test_a_repeated_request_needs_no_engine(make_client, stockfish_path, tmp_path):
    first = analyse(make_client(stockfish_path))
    unusable = tmp_path / "not-an-engine.exe"
    unusable.write_bytes(b"")

    repeated = analyse(make_client(unusable))

    assert repeated.status_code == 200
    assert repeated.json() == first.json()


@pytest.mark.engine
def test_stopping_the_application_stops_the_engine(
    stockfish_path, engine_processes, config_data, write_config
):
    config_data["engine"].update(path=str(stockfish_path), threads=1, hash_mb=16)
    app = create_app(load_config(write_config(config_data)))

    with TestClient(app, base_url=OWN_ADDRESS) as client:
        assert analyse(client).status_code == 200
        assert not engine_processes[0].returncode.done()

    assert engine_processes[0].returncode.done()


def test_the_starting_values_come_from_the_configuration(config_data, make_client):
    config_data["engine"].update(analysis_depth=17, analysis_lines=4)

    response = make_client().get("/api/analysis/defaults")

    assert response.status_code == 200
    assert response.json() == {"depth": 17, "lines": 4}


class WaitingEngine:
    """A stand-in whose analysis ends when it is abandoned or the test releases it."""

    def __init__(self) -> None:
        self.started = threading.Event()
        self.abandoned = threading.Event()
        self.released = threading.Event()

    def analyse(self, board, depth, lines, abandonment) -> Analysis:
        self.started.set()
        deadline = time.monotonic() + WAIT_SECONDS
        while not self.released.wait(0.01):
            try:
                abandonment.check()
            except AnalysisAbandoned:
                self.abandoned.set()
                raise
            assert time.monotonic() < deadline, "the analysis was neither abandoned nor released"
        return Analysis(())

    def close(self) -> None:
        pass


@pytest.fixture
def listen(config_data, write_config):
    """The application on a real port, so that a reader can drop its connection."""
    running: list[tuple[uvicorn.Server, threading.Thread]] = []

    def listen() -> int:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        config_data["server"]["port"] = port
        app = create_app(load_config(write_config(config_data)))
        server = uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
        )
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        running.append((server, thread))
        deadline = time.monotonic() + WAIT_SECONDS
        while not server.started:
            assert thread.is_alive() and time.monotonic() < deadline, "the server did not start"
            time.sleep(0.01)
        return port

    yield listen
    for server, thread in running:
        server.should_exit = True
        thread.join(WAIT_SECONDS)
        assert not thread.is_alive(), "the server did not stop"


def send_analysis_request(port: int, **change) -> socket.socket:
    """Ask for an analysis and leave the answer unread."""
    body = json.dumps(request(**change)).encode("utf-8")
    head = (
        "POST /api/analysis HTTP/1.1\r\n"
        f"Host: 127.0.0.1:{port}\r\n"
        "Content-Type: application/json\r\n"
        f"Content-Length: {len(body)}\r\n"
        "\r\n"
    )
    connection = socket.create_connection(("127.0.0.1", port), timeout=WAIT_SECONDS)
    connection.sendall(head.encode("ascii") + body)
    return connection


def test_a_reader_who_leaves_abandons_the_analysis(listen, monkeypatch):
    engine = WaitingEngine()
    monkeypatch.setattr("chess_analysis.web.app.Engine", lambda settings, data_dir: engine)
    connection = send_analysis_request(listen())
    assert engine.started.wait(WAIT_SECONDS)

    connection.close()

    assert engine.abandoned.wait(WAIT_SECONDS)


def test_a_reader_who_waits_gets_the_answer(listen, monkeypatch):
    engine = WaitingEngine()
    monkeypatch.setattr("chess_analysis.web.app.Engine", lambda settings, data_dir: engine)
    with send_analysis_request(listen()) as connection:
        assert engine.started.wait(WAIT_SECONDS)
        assert not engine.abandoned.wait(0.5)

        engine.released.set()
        answer = connection.recv(4096)

    assert answer.startswith(b"HTTP/1.1 200 ")
    assert not engine.abandoned.is_set()


@pytest.mark.engine
def test_a_dropped_request_frees_the_engine_and_stores_nothing(
    listen, config_data, stockfish_path, engine_processes
):
    config_data["engine"].update(path=str(stockfish_path), threads=1, hash_mb=16)
    port = listen()
    # Ten lines to depth 30 take one thread many minutes.
    connection = send_analysis_request(port, depth=30, lines=10)
    deadline = time.monotonic() + WAIT_SECONDS
    while not engine_processes:
        assert time.monotonic() < deadline, "the engine did not start"
        time.sleep(0.01)
    time.sleep(0.5)

    connection.close()
    following = httpx.post(
        f"http://127.0.0.1:{port}/api/analysis", json=request(lines=1), timeout=WAIT_SECONDS
    )

    assert following.status_code == 200
    assert len(following.json()["lines"]) == 1
    stored = [
        json.loads(path.read_text(encoding="utf-8"))["key"]
        for path in Path(config_data["data_dir"]).rglob("*.json")
    ]
    assert [(key["depth"], key["lines"]) for key in stored] == [(DEPTH, 1)]
    # The same process: it was told to stop, not killed.
    assert len(engine_processes) == 1

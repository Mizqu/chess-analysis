"""The routes that build, show and change repertoires. Tests marked `engine` run Stockfish."""

import json
import threading
from pathlib import Path

import chess
import httpx
import pytest
from fastapi.testclient import TestClient
from repertoire_fakes import SETTINGS, Engine, Explorer, board_after

from chess_analysis.config import load_config
from chess_analysis.engine import EngineError
from chess_analysis.web.app import create_app

OWN_ADDRESS = "http://127.0.0.1:8765"
AFTER_C4 = board_after("c4").fen()
# The user (White) moves in it.
OWN_POSITION = board_after("c4 e5").fen()
# The user moves in it too, at move 3; no main line goes through it.
OFF_LINE_POSITION = board_after("c4 e5 g3 Nc6").fen()


class Lichess:
    """Answers the application's explorer from the positions of a stand-in explorer."""

    def __init__(self) -> None:
        self.explorer = Explorer()
        self.explorer.name("c4", "English Opening")
        self.explorer.name("c4 e5", "English Opening: King's English Variation")
        self.explorer.name("c4 c5", "English Opening: Symmetrical Variation")
        self.explorer.add("c4", e5=600, c5=400)
        self.explorer.add("c4 e5", Nc3=(600, 0, 400), g3=(700, 0, 300))
        self.explorer.add("c4 c5", Nc3=1000)
        self.requests: list[httpx.Request] = []
        self.status = 200
        # Cleared by a test that wants the answers to wait.
        self.open = threading.Event()
        self.open.set()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert self.open.wait(timeout=10)
        self.requests.append(request)
        if self.status != 200:
            return httpx.Response(self.status)
        found = self.explorer.statistics(chess.Board(request.url.params["fen"]))
        return httpx.Response(200, json=found.model_dump(mode="json"))


@pytest.fixture
def configured(config_data, write_config, monkeypatch):
    monkeypatch.setenv("LICHESS_TOKEN", "not-a-real-token")
    config_data["explorer"]["request_interval_seconds"] = 0.001
    config_data["repertoire"] = dict(SETTINGS)
    # Within these short main lines.
    config_data["catalog"]["position_move"] = SETTINGS["target_move"]
    return config_data


@pytest.fixture
def serve(configured, write_config):
    """A running application on the data directory of the test."""
    clients: list[TestClient] = []

    def serve(lichess) -> TestClient:
        app = create_app(
            load_config(write_config(configured)),
            explorer_transport=httpx.MockTransport(lichess),
        )
        client = TestClient(app, base_url=OWN_ADDRESS)
        client.__enter__()
        clients.append(client)
        return client

    yield serve
    for client in clients:
        client.__exit__(None, None, None)


@pytest.fixture
def engine(monkeypatch) -> Engine:
    """A stand-in for the engine of the application."""
    stand_in = Engine()
    monkeypatch.setattr("chess_analysis.web.app.Engine", lambda settings, data_dir: stand_in)
    return stand_in


def events(client: TestClient, opening: str = "english") -> list[tuple[str, dict]]:
    """The events of the opening's build, read until it is over."""
    response = client.get(f"/api/openings/{opening}/build/events")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    found = []
    for block in response.text.strip().split("\n\n"):
        name, data = block.split("\n")
        found.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return found


def build(client: TestClient, opening: str = "english", refresh: bool = False):
    """Build to the end and return the last event."""
    response = client.post(f"/api/openings/{opening}/build", json={"refresh": refresh})
    assert response.status_code == 202, response.text
    return events(client, opening)[-1]


def choose(client: TestClient, move: str | None, fen: str = OWN_POSITION):
    return client.put("/api/openings/english/choices", json={"fen": fen, "move": move})


def english_summary(client: TestClient) -> dict:
    openings = client.get("/api/openings").json()["openings"]
    return next(opening for opening in openings if opening["id"] == "english")


def test_an_unbuilt_opening_has_no_repertoire(serve, engine):
    client = serve(Lichess())

    summary = english_summary(client)

    assert (summary["repertoire"], summary["build"]) == (None, None)
    response = client.get("/api/openings/english")
    assert response.status_code == 404
    assert "zbudowany" in response.json()["detail"]
    assert client.get("/api/openings/english/build/events").status_code == 404


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "/api/openings/french", None),
        ("POST", "/api/openings/french/build", {"refresh": False}),
        ("GET", "/api/openings/french/build/events", None),
        ("PUT", "/api/openings/french/choices", {"fen": OWN_POSITION, "move": None}),
    ],
)
def test_an_unknown_opening_is_not_found(serve, engine, method, path, body):
    assert serve(Lichess()).request(method, path, json=body).status_code == 404


def test_a_build_reports_progress_and_gives_the_repertoire(serve, engine):
    client = serve(Lichess())

    started = client.post("/api/openings/english/build", json={"refresh": False})
    reported = events(client)

    assert started.status_code == 202
    assert started.json()["status"] == "running"
    assert reported[-1] == ("done", {})
    for name, data in reported[:-1]:
        assert name == "progress"
        assert set(data) == {"stage", "done", "total"}
    summary = english_summary(client)
    assert summary["repertoire"] == {
        "variant_count": 2,
        "requested_variants": 5,
        "coverage": 1.0,
    }
    assert summary["build"]["status"] == "done"

    shown = client.get("/api/openings/english").json()

    assert set(shown) == {
        "opening_id",
        "name",
        "color",
        "opening_moves",
        "start_fen",
        "requested_variants",
        "coverage",
        "variants",
        "choices",
    }
    assert (shown["name"], shown["color"], shown["choices"]) == ("Partia angielska", "white", [])
    assert shown["start_fen"] == AFTER_C4
    first = shown["variants"][0]
    assert set(first) == {
        "id",
        "name",
        "share",
        "low_data",
        "moves",
        "own_positions",
        "mistakes",
        "explanation",
    }
    assert (first["name"], first["share"]) == ("English Opening: King's English Variation", 0.6)
    assert [move["san"] for move in first["moves"]] == ["e5", "g3"]
    assert first["own_positions"][0] == {
        "ply": 1,
        "recommended": {"uci": "g2g3", "san": "g3"},
        "out_of_practice": False,
        "chosen": None,
        "loss": 0.0,
        "warning": False,
        "candidates": [
            {"uci": "b1c3", "san": "Nc3", "loss": 0.0},
            {"uci": "g2g3", "san": "g3", "loss": 0.0},
        ],
    }


def test_the_progress_of_a_running_build_is_listed(serve, engine):
    lichess = Lichess()
    lichess.open.clear()
    client = serve(lichess)

    client.post("/api/openings/english/build", json={"refresh": False})
    running = english_summary(client)["build"]
    lichess.open.set()
    events(client)

    assert running == {
        "opening_id": "english",
        "status": "running",
        "progress": {"stage": "tree", "done": 0, "total": 100},
        "error": None,
    }


@pytest.mark.parametrize("opening", ["english", "caro-kann"])
def test_a_second_build_is_rejected_while_one_runs(serve, engine, opening):
    lichess = Lichess()
    lichess.open.clear()
    client = serve(lichess)
    client.post("/api/openings/english/build", json={"refresh": False})

    second = client.post(f"/api/openings/{opening}/build", json={"refresh": False})
    changed = choose(client, "g1f3")
    lichess.open.set()
    last = events(client)[-1]

    assert second.status_code == 409
    assert "Partia angielska" in second.json()["detail"]
    assert changed.status_code == 409
    assert last == ("done", {})
    # The rejected choice was not saved.
    assert client.get("/api/openings/english").json()["choices"] == []
    assert build(client, "english") == ("done", {})


def failing_explorer(lichess: Lichess, engine: Engine, monkeypatch) -> str:
    lichess.status = 401
    return "LICHESS_TOKEN"


def failing_engine(lichess: Lichess, engine: Engine, monkeypatch) -> str:
    def crash(*arguments):
        raise EngineError("Silnik przerwał analizę.")

    monkeypatch.setattr(engine, "evaluate_moves", crash)
    return "Silnik przerwał analizę."


def failing_disk(lichess: Lichess, engine: Engine, monkeypatch) -> str:
    def full(*arguments):
        raise OSError("no space left")

    monkeypatch.setattr("chess_analysis.repertoire.storage.RepertoireStore.save", full)
    return "no space left"


def failing_program(lichess: Lichess, engine: Engine, monkeypatch) -> str:
    def crash(*arguments):
        raise KeyError("unexpected")

    monkeypatch.setattr(engine, "evaluate_moves", crash)
    return "KeyError"


@pytest.mark.parametrize(
    "failure", [failing_explorer, failing_engine, failing_disk, failing_program]
)
def test_a_failed_build_keeps_the_previous_repertoire_and_says_why(
    serve, engine, monkeypatch, failure
):
    lichess = Lichess()
    client = serve(lichess)
    build(client)
    before = client.get("/api/openings/english").json()
    # A changed explorer, so that a build that succeeded would change the repertoire.
    lichess.explorer.add("c4", c5=1000)
    reason = failure(lichess, engine, monkeypatch)

    name, data = build(client, refresh=True)

    assert name == "error"
    assert set(data) == {"message"}
    assert reason in data["message"]
    assert client.get("/api/openings/english").json() == before
    summary = english_summary(client)
    assert (summary["build"]["status"], summary["build"]["error"]) == ("failed", data["message"])
    assert summary["repertoire"]["variant_count"] == 2


def test_building_again_after_a_failure_succeeds(serve, engine):
    lichess = Lichess()
    lichess.status = 401
    client = serve(lichess)
    assert build(client)[0] == "error"
    assert english_summary(client)["repertoire"] is None

    lichess.status = 200

    assert build(client) == ("done", {})


def test_only_a_refresh_asks_the_explorer_for_cached_positions(serve, engine):
    lichess = Lichess()
    client = serve(lichess)
    build(client)
    first = len(lichess.requests)
    lichess.explorer.add("c4", c5=1000)

    build(client)
    after_rebuild = len(lichess.requests)
    unchanged = client.get("/api/openings/english").json()["variants"]
    build(client, refresh=True)
    refreshed = client.get("/api/openings/english").json()["variants"]

    assert (first > 0, after_rebuild) == (True, first)
    assert len(unchanged) == 2
    assert [variant["name"] for variant in refreshed] == [
        "English Opening: Symmetrical Variation"
    ]
    positions = [request.url.params["fen"] for request in lichess.requests[first:]]
    assert len(positions) == len(set(positions)) > 0


def test_a_choice_rebuilds_the_repertoire_and_removing_it_restores_it(serve, engine):
    engine.rate("c4 e5", Nf3=-200)
    client = serve(Lichess())
    build(client)
    recommended = client.get("/api/openings/english").json()

    saved = choose(client, "g1f3")
    assert saved.status_code == 202
    assert events(client)[-1] == ("done", {})
    changed = client.get("/api/openings/english").json()

    first = changed["variants"][0]
    assert [move["san"] for move in first["moves"]] == ["e5", "Nf3"]
    own = first["own_positions"][0]
    assert (own["chosen"], own["warning"]) == ({"uci": "g1f3", "san": "Nf3"}, True)
    assert own["recommended"] == {"uci": "g2g3", "san": "g3"}
    assert changed["choices"] == [
        {
            "fen": "rnbqkbnr/pppp1ppp/8/4p3/2P5/8/PP1PPPPP/RNBQKBNR w KQkq - 0 2",
            "move": {"uci": "g1f3", "san": "Nf3"},
            "assessment": {"loss": own["loss"], "warning": True},
        }
    ]

    assert choose(client, None, changed["choices"][0]["fen"]).status_code == 202
    assert events(client)[-1] == ("done", {})
    assert client.get("/api/openings/english").json() == recommended


@pytest.mark.parametrize(
    ("centipawns", "loss", "warned"), [(-20, 0.0184, False), (-200, 0.1762, True)]
)
def test_a_choice_off_the_main_lines_has_its_loss_and_move_number(
    serve, engine, centipawns, loss, warned
):
    engine.rate("c4 e5 g3 Nc6", Nf3=centipawns)
    first = serve(Lichess())
    build(first)
    recommended = first.get("/api/openings/english").json()

    assert choose(first, "g1f3", OFF_LINE_POSITION).status_code == 202
    assert events(first)[-1] == ("done", {})
    shown = first.get("/api/openings/english").json()

    [saved] = shown["choices"]
    assert saved == {
        "fen": "r1bqkbnr/pppp1ppp/2n5/4p3/2P5/6P1/PP1PPP1P/RNBQKBNR w KQkq - 0 3",
        "move": {"uci": "g1f3", "san": "Nf3"},
        "assessment": {"loss": pytest.approx(loss, abs=1e-4), "warning": warned},
    }
    assert shown["variants"] == recommended["variants"]
    assert serve(Lichess()).get("/api/openings/english").json() == shown

    assert choose(first, None, saved["fen"]).status_code == 202
    assert events(first)[-1] == ("done", {})
    assert first.get("/api/openings/english").json() == recommended


def test_a_choice_has_no_assessment_until_a_build_has_evaluated_it(
    serve, engine, monkeypatch
):
    client = serve(Lichess())
    build(client)
    choose(client, "g1f3", OFF_LINE_POSITION)
    events(client)

    # Another move in the same position, with a build that fails.
    failing_engine(None, engine, monkeypatch)
    choose(client, "d2d3", OFF_LINE_POSITION)
    assert events(client)[-1][0] == "error"

    [saved] = client.get("/api/openings/english").json()["choices"]
    assert (saved["move"]["uci"], saved["assessment"]) == ("d2d3", None)


def test_choices_and_a_repertoire_saved_by_an_earlier_version_are_shown(
    serve, engine, configured
):
    engine.rate("c4 e5 g3 Nc6", Nf3=-200)
    client = serve(Lichess())
    build(client)
    data_dir = Path(configured["data_dir"])
    path = data_dir / "repertoires" / "english.json"
    stored = json.loads(path.read_text(encoding="utf-8"))
    stored["schema_version"] = 1
    del stored["repertoire"]["assessed_choices"]
    path.write_text(json.dumps(stored), encoding="utf-8")
    position = board_after("c4 e5 g3 Nc6").epd()
    (data_dir / "choices").mkdir()
    (data_dir / "choices" / "english.json").write_text(
        json.dumps({"schema_version": 1, "choices": {position: "g1f3"}}), encoding="utf-8"
    )

    [before] = client.get("/api/openings/english").json()["choices"]
    assert build(client) == ("done", {})
    [after] = client.get("/api/openings/english").json()["choices"]

    # The move number was not saved then.
    assert before == {
        "fen": f"{position} 0 1",
        "move": {"uci": "g1f3", "san": "Nf3"},
        "assessment": None,
    }
    assert after["assessment"]["warning"] is True
    assert after["fen"] == before["fen"]


def test_a_choice_is_kept_for_the_next_start_of_the_application(serve, engine):
    first = serve(Lichess())
    choose(first, "b1c3")
    events(first)

    second = serve(Lichess())

    assert second.get("/api/openings/english").json()["choices"][0]["move"]["uci"] == "b1c3"


@pytest.mark.parametrize(
    ("fen", "move", "reason"),
    [
        ("not a position", "g2g3", "FEN"),
        # Black, the opponent, is to move.
        (AFTER_C4, "e7e5", "nie rusza"),
        (OWN_POSITION, "g2g5", "Nielegalny"),
        (OWN_POSITION, "0000", "Nielegalny"),
        (OWN_POSITION, "castle", "Nielegalny"),
    ],
)
def test_an_impossible_choice_is_rejected(serve, engine, fen, move, reason):
    client = serve(Lichess())

    response = choose(client, move, fen)

    assert response.status_code == 422
    assert reason in response.json()["detail"]
    assert english_summary(client)["build"] is None


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("choices", {"fen": OWN_POSITION}),
        ("choices", {"move": "g2g3"}),
        ("build", {}),
        ("build", {"refresh": "sometimes"}),
    ],
)
def test_an_incomplete_request_is_rejected(serve, engine, path, body):
    client = serve(Lichess())
    method = "PUT" if path == "choices" else "POST"

    response = client.request(method, f"/api/openings/english/{path}", json=body)

    assert response.status_code == 422
    assert english_summary(client)["build"] is None


def test_an_unreadable_choice_file_is_reported(serve, engine, configured):
    client = serve(Lichess())
    build(client)
    path = Path(configured["data_dir"], "choices", "english.json")
    path.parent.mkdir(parents=True)
    path.write_text("{", encoding="utf-8")

    name, data = build(client)
    changed = choose(client, "g1f3")
    shown = client.get("/api/openings/english")

    assert name == "error"
    assert "english.json" in data["message"]
    for response in (changed, shown):
        assert response.status_code == 500
        assert "english.json" in response.json()["detail"]
    assert path.read_text(encoding="utf-8") == "{"


def test_a_built_repertoire_works_without_the_network_after_a_restart(serve, engine):
    first = serve(Lichess())
    build(first)
    before = first.get("/api/openings/english").json()

    def offline(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no network", request=request)

    second = serve(offline)

    assert second.get("/api/openings/english").json() == before
    assert build(second) == ("done", {})
    assert second.get("/api/openings/english").json() == before


@pytest.mark.engine
def test_a_rebuild_without_changes_needs_no_requests_and_no_new_analyses(
    serve, configured, stockfish_path, engine_processes
):
    configured["engine"].update(path=str(stockfish_path), threads=1, hash_mb=16, build_depth=8)
    lichess = Lichess()
    first = serve(lichess)
    # A choice off the main lines needs an analysis of its own.
    assert choose(first, "h2h4", OFF_LINE_POSITION).status_code == 202
    assert events(first)[-1] == ("done", {})
    before = first.get("/api/openings/english").json()
    assert before["choices"][0]["assessment"] is not None
    requests, processes = len(lichess.requests), len(engine_processes)
    assert (requests > 0, processes) == (True, 1)

    second = serve(lichess)
    assert build(second) == ("done", {})

    assert second.get("/api/openings/english").json() == before
    assert len(lichess.requests) == requests
    # The engine starts for the first analysis that is not on disk.
    assert len(engine_processes) == processes

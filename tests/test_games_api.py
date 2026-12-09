"""The routes of the collection of games (specification 4.8, 4.10 and 6.1)."""

from datetime import UTC, datetime

import httpx
import pytest
import uvicorn
from chess_com_substitute import USERNAME, ChessComSubstitute, archive_game
from claude_substitute import ClaudeSubstitute
from fastapi.testclient import TestClient
from served_app import events_of, serve, wait_for  # noqa: F401 (`serve` is a fixture)

from chess_analysis.__main__ import main
from chess_analysis.config import load_config
from chess_analysis.game_collection.games import Game, select_games
from chess_analysis.game_collection.storage import GameStore
from chess_analysis.move_classification import CATEGORIES_VERSION
from chess_analysis.web.app import create_app

OWN_ADDRESS = "http://127.0.0.1:8765"
# A month that is over, so that the checks of the running application never touch it.
OLD_MONTH = {"year": 2025, "month": 3}


def old_game(number: int, **facts) -> dict:
    return archive_game(number, ended=datetime(2025, 3, number, 12, tzinfo=UTC), **facts)


def uuids(*numbers: int) -> list[str]:
    return [archive_game(number)["uuid"] for number in numbers]


@pytest.fixture
def substitute() -> ChessComSubstitute:
    return ChessComSubstitute()


@pytest.fixture
def store(config_data, tmp_path) -> GameStore:
    return GameStore(tmp_path / "data")


@pytest.fixture
def start(config_data, write_config, substitute):
    """A running application, whose synchronisation has made its first check."""
    clients: list[TestClient] = []

    def start() -> TestClient:
        app = create_app(
            load_config(write_config(config_data)),
            chess_com_transport=httpx.MockTransport(substitute),
        )
        client = TestClient(app, base_url=OWN_ADDRESS)
        client.__enter__()
        clients.append(client)
        wait_for(lambda: client.get("/api/games").json()["sync"]["checked_at"] is not None)
        return client

    yield start
    for client in clients:
        client.__exit__(None, None, None)


@pytest.fixture
def filled(store) -> None:
    """A collection of five analysed games that differ in what the list filters by."""
    entries = [
        old_game(1, time_class="blitz", color="white", result="win"),
        old_game(2, time_class="blitz", color="black", result="loss"),
        old_game(3, time_class="rapid", color="white", result="draw"),
        old_game(4, time_class="bullet", color="black", result="win"),
        old_game(5, time_class="daily", color="white", result="loss"),
    ]
    # The first moves give a game its opening; the other games belong to none.
    openings = {1: ("english", "1. c4 e5 *"), 2: ("caro-kann", "1. e4 c6 *")}
    openings[3] = openings[1]
    # Every record has two moves.
    analysed = {
        "state": "ready",
        "categories_version": CATEGORIES_VERSION,
        "depth": 16,
        "moves": [{"uci": "e2e4", "category": "good", "loss": 0, "clock": None}] * 2,
        "positions": [{"cp": 0, "mate": None, "best": None}] * 3,
    }
    games = []
    for number, game in enumerate(select_games(entries, USERNAME).games, start=1):
        opening_id, pgn = openings.get(number, (None, game.pgn))
        stored = game.model_dump() | {"opening_id": opening_id, "pgn": pgn, "analysis": analysed}
        games.append(Game.model_validate(stored))
    store.add(games)


def listed(client: TestClient, **filters) -> list[str]:
    response = client.get("/api/games", params=filters)
    assert response.status_code == 200, response.text
    return [game["uuid"] for game in response.json()["games"]]


def test_the_start_imports_the_current_month(start, substitute):
    now = datetime.now(UTC)
    substitute.months[f"{now:%Y-%m}"] = [archive_game(1, ended=now)]

    body = start().get("/api/games").json()

    assert [game["uuid"] for game in body["games"]] == uuids(1)
    assert body["sync"]["outcome"] == "new_games"
    assert body["sync"]["added"] == 1
    assert body["sync"]["message"] is None
    assert datetime.fromisoformat(body["sync"]["next_check_at"]) > now


def test_the_list_describes_each_game_newest_first(filled, start):
    games = start().get("/api/games").json()["games"]

    assert [game["uuid"] for game in games] == uuids(5, 4, 3, 2, 1)
    assert games[-1] == {
        "uuid": uuids(1)[0],
        "url": "https://www.chess.com/game/live/1",
        "end_time": int(datetime(2025, 3, 1, 12, tzinfo=UTC).timestamp()),
        "time_class": "blitz",
        "time_control": "180",
        "rated": True,
        "white": {"username": "Test-Player", "rating": 1000, "result": "win"},
        "black": {"username": "opponent-1", "rating": 1100, "result": "resigned"},
        "color": "white",
        "result": "win",
        "opening_id": "english",
        "chess_com_accuracy": None,
        "analysis_state": "ready",
        "error_counts": {"miss": 0, "mistake": 0, "blunder": 0},
        "accuracy": {"white": 100, "black": 100},
    }


@pytest.mark.parametrize(
    ("filters", "numbers"),
    [
        ({"time_class": "blitz"}, [2, 1]),
        ({"time_class": "bullet"}, [4]),
        ({"time_class": "rapid"}, [3]),
        ({"time_class": "daily"}, [5]),
        ({"color": "white"}, [5, 3, 1]),
        ({"color": "black"}, [4, 2]),
        ({"result": "win"}, [4, 1]),
        ({"result": "draw"}, [3]),
        ({"result": "loss"}, [5, 2]),
        ({"opening_id": "english"}, [3, 1]),
        ({"opening_id": "caro-kann"}, [2]),
        ({"opening_id": "none"}, [5, 4]),
        ({"time_class": "blitz", "color": "black"}, [2]),
        ({"color": "white", "result": "loss", "opening_id": "none"}, [5]),
        ({"time_class": "blitz", "opening_id": "english", "result": "loss"}, []),
    ],
)
def test_the_filters_of_the_list_combine(filters, numbers, filled, start):
    assert listed(start(), **filters) == uuids(*numbers)


@pytest.mark.parametrize(
    "filters",
    [
        {"time_class": "classical"},
        {"color": "green"},
        {"result": "won"},
        {"opening_id": "sicilian"},
    ],
)
def test_an_unknown_filter_value_is_refused(filters, start):
    assert start().get("/api/games", params=filters).status_code == 422


def test_one_game_comes_with_its_moves(filled, start):
    response = start().get(f"/api/games/{uuids(3)[0]}")

    assert response.status_code == 200
    assert response.json()["pgn"] == "1. c4 e5 *"
    assert [move["san"] for move in response.json()["moves"]] == ["c4", "e5"]
    assert response.json()["opening_id"] == "english"


def test_the_moves_of_a_game_come_with_the_time_spent_on_them(store, start):
    # 600+5: White's clock 590, 585; Black's 595, 598. Worked out by hand, a move costs
    # the previous clock - the clock after it + 5: White's second 590-585+5 = 10, Black's
    # second 595-598+5 = 2, and each player's first move 0.
    timed = (
        "1. e4 {[%clk 0:09:50]} e5 {[%clk 0:09:55]} "
        "2. Nf3 {[%clk 0:09:45]} Nc6 {[%clk 0:09:58]} *"
    )
    untimed = "1. e4 e5 2. Nf3 Nc6 *"
    analysed = {
        "state": "ready",
        "categories_version": CATEGORIES_VERSION,
        "depth": 16,
        "moves": [{"uci": "e2e4", "category": "good", "loss": 0, "clock": None}] * 4,
        "positions": [{"cp": 0, "mate": None, "best": None}] * 5,
    }
    entries = [old_game(1) | {"pgn": timed}, old_game(2) | {"pgn": untimed}]
    entries = [entry | {"time_control": "600+5"} for entry in entries]
    store.add(
        [
            Game.model_validate(game.model_dump() | {"analysis": analysed})
            for game in select_games(entries, USERNAME).games
        ]
    )
    client = start()

    def spent(number: int) -> list:
        game = client.get(f"/api/games/{uuids(number)[0]}").json()
        return [move["spent"] for move in game["moves"]]

    assert spent(1) == [0, 0, 10, 2]
    assert spent(2) == [None] * 4


def test_the_start_reads_the_accuracies_of_chess_com_for_the_collected_games(
    filled, start, substitute
):
    accuracies = {"white": 63.44, "black": 86.16}
    substitute.months["2025-03"] = [
        old_game(1, time_class="blitz") | {"pgn": "1. c4 e5 *", "accuracies": accuracies}
    ]
    client = start()

    def entry() -> dict:
        return client.get("/api/games").json()["games"][-1]

    wait_for(lambda: entry()["chess_com_accuracy"] is not None)

    assert (entry()["chess_com_accuracy"], entry()["analysis_state"]) == (accuracies, "ready")
    reviewed = client.get(f"/api/games/{uuids(1)[0]}").json()
    assert (reviewed["chess_com_accuracy"], reviewed["depth"]) == (accuracies, 16)


def test_a_game_outside_the_collection_is_not_found(filled, start):
    assert start().get(f"/api/games/{uuids(9)[0]}").status_code == 404


def test_refreshing_now_asks_chess_com_again(start, substitute):
    client = start()
    now = datetime.now(UTC)
    substitute.months[f"{now:%Y-%m}"] = [archive_game(1, ended=now)]

    response = client.post("/api/games/sync")

    assert response.status_code == 202
    assert response.json()["next_check_at"]
    # The next check by itself would be 20 s away, longer than this waits.
    wait_for(lambda: listed(client) == uuids(1))


def test_a_month_is_fetched_and_then_has_nothing_new(start, substitute):
    client = start()
    substitute.months["2025-03"] = [old_game(1), old_game(2)]

    first = client.post("/api/games/months", json=OLD_MONTH)
    second = client.post("/api/games/months", json=OLD_MONTH)

    assert first.status_code == 200
    assert first.json() == {"month": "2025-03", "added": 2, "problem": None}
    assert second.json() == {"month": "2025-03", "added": 0, "problem": None}
    assert listed(client) == uuids(2, 1)


@pytest.mark.parametrize(
    ("reply", "status"),
    [
        (httpx.ConnectError("no network"), 502),
        (httpx.Response(500), 502),
        (httpx.Response(200, json={}), 502),
        (httpx.Response(429), 429),
    ],
)
def test_a_month_that_chess_com_does_not_give_is_reported(reply, status, start, substitute):
    client = start()
    substitute.replies.append(reply)

    response = client.post("/api/games/months", json=OLD_MONTH)

    assert response.status_code == status
    assert "chess.com" in response.json()["detail"]
    assert client.get("/api/games").json()["sync"]["outcome"] == "error"


def test_a_month_that_cannot_be_stored_is_reported(start, substitute, tmp_path):
    client = start()
    broken = tmp_path / "data" / "games" / "2025-03.json"
    broken.parent.mkdir(parents=True, exist_ok=True)
    broken.write_text("half a fi", encoding="utf-8")
    substitute.months["2025-03"] = [old_game(1)]

    response = client.post("/api/games/months", json=OLD_MONTH)

    assert response.status_code == 500
    assert "2025-03.json" in response.json()["detail"]


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"year": 2025},
        {"month": 3},
        {"year": 2025, "month": 0},
        {"year": 2025, "month": 13},
        {"year": 0, "month": 3},
        {"year": "2025", "month": 3},
        {"year": 2025, "month": 3.5},
    ],
)
def test_a_request_that_names_no_month_is_refused(body, start, substitute):
    client = start()
    asked = len(substitute.requests)

    assert client.post("/api/games/months", json=body).status_code == 422
    assert len(substitute.requests) == asked


def test_an_unavailable_chess_com_leaves_the_stored_games(filled, start, substitute):
    substitute.replies.append(httpx.ConnectError("no network"))

    client = start()

    sync = client.get("/api/games").json()["sync"]
    assert sync["outcome"] == "error"
    assert sync["next_check_at"]
    assert len(listed(client)) == 5


def test_an_open_stream_receives_new_games_and_the_status(serve, substitute):  # noqa: F811
    client = serve(ClaudeSubstitute(), chess_com_transport=httpx.MockTransport(substitute))
    wait_for(lambda: client.get("/api/games").json()["sync"]["checked_at"] is not None)
    substitute.months["2025-03"] = [old_game(1)]

    with client.stream("GET", "/api/games/events") as response:
        assert response.headers["content-type"].startswith("text/event-stream")
        events = events_of(response.iter_lines())
        name, status = next(events)
        assert (name, status["outcome"]) == ("sync_status", "unchanged")

        client.post("/api/games/months", json=OLD_MONTH).raise_for_status()

        name, game = next(events)
        assert (name, game["uuid"], game["opening_id"]) == ("game_added", uuids(1)[0], None)
        name, status = next(events)
        assert (name, status["outcome"], status["added"]) == ("sync_status", "new_games", 1)


@pytest.mark.parametrize("name", ["2026-11.json", "sync.json"])
def test_the_application_does_not_start_on_a_data_file_of_an_unknown_version(
    name, config_data, write_config, tmp_path, monkeypatch
):
    started = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **options: started.append(app))
    path = tmp_path / "data" / "games" / name
    path.parent.mkdir(parents=True)
    path.write_text('{"schema_version": 99}', encoding="utf-8")

    with pytest.raises(SystemExit) as stopped:
        main(["--config", str(write_config(config_data))])

    assert str(path) in str(stopped.value)
    assert started == []

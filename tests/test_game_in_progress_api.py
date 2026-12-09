"""The moves of the game that the user is playing (game preparation specification 4.2, 4.4,
5.4).

No route reports the state, by design (2.1), so the tests read it from the application's
object that holds it. The sent games are those of tests/data/chess_com_game_page.
"""

import logging

import httpx
import pytest
from chess_com_substitute import GAME_NOT_FOUND, ChessComSubstitute
from fastapi.testclient import TestClient
from game_page_samples import page
from served_app import wait_for

from chess_analysis.config import load_config
from chess_analysis.game_collection import game_in_progress
from chess_analysis.game_collection.events import GameFeed
from chess_analysis.game_collection.storage import GameStore
from chess_analysis.repertoire.storage import DataFileError
from chess_analysis.web.app import create_app
from chess_analysis.web.local_only import EXTENSION_ORIGIN

OWN_ADDRESS = "http://127.0.0.1:8765"
ROUTE = "/api/games/in-progress"
# A short game of the user, whose page can be imported.
NUMBER = 900000000011
OTHER_NUMBER = 987654321987
# Specification 5.4.
MINUTES_15 = 15 * 60
# Knights out and back: legal however often it is repeated.
SHUFFLE = ["Nf3", "Nf6", "Ng1", "Ng8"]


class Clock:
    def __init__(self) -> None:
        self.seconds = 1000.0

    def __call__(self) -> float:
        return self.seconds


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def substitute() -> ChessComSubstitute:
    substitute = ChessComSubstitute()
    substitute.pages[NUMBER] = httpx.Response(200, json={"game": page(NUMBER)})
    return substitute


@pytest.fixture
def start(config_data, write_config, substitute, clock, monkeypatch):
    """A running application, whose synchronisation has finished its first check.

    The check is over once it has published its status: its state is stored by then, so
    a test that compares the data directory or the announcements starts when both are
    quiet. The status alone shows the check before its state is written.
    """
    clients: list[TestClient] = []
    published: list[str] = []
    publish = GameFeed.publish

    def record(feed: GameFeed, name: str, data: dict) -> None:
        publish(feed, name, data)
        published.append(name)

    monkeypatch.setattr(GameFeed, "publish", record)

    def start() -> TestClient:
        app = create_app(
            load_config(write_config(config_data)),
            chess_com_transport=httpx.MockTransport(substitute),
            monotonic=clock,
        )
        checks = published.count("sync_status")
        client = TestClient(app, base_url=OWN_ADDRESS)
        client.__enter__()
        clients.append(client)
        wait_for(lambda: published.count("sync_status") > checks)
        return client

    yield start
    for client in clients:
        client.__exit__(None, None, None)


@pytest.fixture
def client(start) -> TestClient:
    return start()


def report(client: TestClient, moves, number: int = NUMBER, **headers) -> httpx.Response:
    return client.post(ROUTE, json={"number": str(number), "moves": moves}, headers=headers)


def held(client: TestClient) -> tuple[int, list[str]] | None:
    """The number and the moves, in UCI, of the game that the application holds."""
    game = client.app.state.game_in_progress.current()
    return None if game is None else (game.number, [move.uci() for move in game.moves])


def test_legal_moves_are_taken_with_an_answer_without_a_body(client):
    response = report(client, ["e4", "e5", "Nf3"])

    assert response.status_code == 204
    assert response.content == b""
    assert held(client) == (NUMBER, ["e2e4", "e7e5", "g1f3"])


@pytest.mark.parametrize("moves", [[], ["d4"], (SHUFFLE * 150)], ids=["none", "one", "600"])
def test_a_list_of_up_to_600_plies_is_taken(client, moves):
    assert report(client, moves).status_code == 204
    assert len(held(client)[1]) == len(moves)


def test_a_number_of_20_digits_is_taken(client):
    assert report(client, ["e4"], number=10**19).status_code == 204
    assert held(client) == (10**19, ["e2e4"])


def body(**changes) -> dict:
    return {"number": str(NUMBER), "moves": ["d4", "d5"]} | changes


REFUSED = {
    "an illegal move": body(moves=["d4", "d4"]),
    "a move of the other side": body(moves=["e5"]),
    "no move at all": body(moves=["d4", "zz9"]),
    "a null move": body(moves=["--"]),
    "an empty text": body(moves=[""]),
    "a move that is a number": body(moves=[4]),
    "moves that are one text": body(moves="d4 d5"),
    "601 plies": body(moves=(SHUFFLE * 151)[:601]),
    "no moves": {"number": str(NUMBER)},
    "no number": {"moves": ["d4"]},
    "a number that is not text": body(number=NUMBER),
    "a number that starts with 0": body(number="0123"),
    "zero": body(number="0"),
    "21 digits": body(number="1" * 21),
    "a number with letters": body(number="12a"),
    "a number with a new line": body(number="12\n"),
    "digits that are not ASCII": body(number="١٢"),
    "an unknown field": body(clock="1:00"),
    "no object": ["d4"],
}


@pytest.mark.parametrize("case", REFUSED.keys())
def test_a_refused_request_leaves_the_state_as_it_was(client, case):
    report(client, ["e4", "e5"], number=OTHER_NUMBER)

    response = client.post(ROUTE, json=REFUSED[case])

    assert response.status_code == 422
    assert held(client) == (OTHER_NUMBER, ["e2e4", "e7e5"])


def test_a_refusal_repeats_nothing_of_the_request(client):
    response = report(client, ["Nc3", "Nc3"], number=OTHER_NUMBER)

    assert response.status_code == 422
    assert list(response.json()) == ["detail"]
    assert "Nc3" not in response.text
    assert str(OTHER_NUMBER) not in response.text


@pytest.mark.parametrize("content", [b"", b"{", b"d4"])
def test_a_body_that_is_no_json_is_refused(client, content):
    response = client.post(ROUTE, content=content, headers={"content-type": "application/json"})

    assert response.status_code == 422
    assert held(client) is None


def test_the_next_list_of_the_same_game_replaces_the_one_before(client):
    report(client, ["e4", "e5"])

    report(client, ["e4", "e5", "Nf3"])

    assert held(client) == (NUMBER, ["e2e4", "e7e5", "g1f3"])


def test_a_move_taken_back_drops_what_followed_the_common_start(client):
    report(client, ["e4", "e5", "Nf3", "Nc6"])

    report(client, ["e4", "c5"])

    assert held(client) == (NUMBER, ["e2e4", "c7c5"])


def test_another_number_replaces_the_game(client):
    report(client, ["e4", "e5"])

    report(client, ["d4"], number=OTHER_NUMBER)

    assert held(client) == (OTHER_NUMBER, ["d2d4"])


def test_the_game_is_dropped_after_15_minutes_without_a_request(client, clock):
    report(client, ["e4"])

    clock.seconds += MINUTES_15 - 1
    assert held(client) == (NUMBER, ["e2e4"])
    clock.seconds += 1
    assert held(client) is None


def test_each_request_starts_the_15_minutes_again(client, clock):
    report(client, ["e4"])
    clock.seconds += MINUTES_15 - 1
    report(client, ["e4"])

    clock.seconds += MINUTES_15 - 1

    assert held(client) == (NUMBER, ["e2e4"])


def test_a_refused_request_does_not_start_the_15_minutes_again(client, clock):
    report(client, ["e4"])
    clock.seconds += MINUTES_15 - 1
    report(client, ["e4", "e4"])

    clock.seconds += 1

    assert held(client) is None


def test_an_abandoned_game_is_dropped_though_nobody_asks_for_it(client, monkeypatch):
    # The clock of the test stands still, so only the application's own timer can drop it.
    monkeypatch.setattr(game_in_progress, "ABANDONED_AFTER_SECONDS", 0.05)

    report(client, ["e4"])

    wait_for(lambda: held(client) is None)


def test_the_state_ends_with_the_application(config_data, write_config):
    app = create_app(load_config(write_config(config_data)))
    with TestClient(app, base_url=OWN_ADDRESS) as client:
        report(client, ["e4"])

    assert app.state.game_in_progress.current() is None


def test_nothing_is_stored_listed_or_announced(client, tmp_path, monkeypatch):
    data = tmp_path / "data"
    before = {path: path.stat().st_mtime_ns for path in data.rglob("*")}
    announced = []
    monkeypatch.setattr(GameFeed, "publish", lambda self, name, data: announced.append(name))

    report(client, ["e4", "e5"])
    report(client, ["e4", "e5", "Nf3"])

    assert {path: path.stat().st_mtime_ns for path in data.rglob("*")} == before
    assert client.get("/api/games").json()["games"] == []
    assert announced == []


def test_no_route_shows_the_game(client):
    report(client, ["e4", "e5"])

    response = client.get(ROUTE)

    assert response.status_code == 404
    assert response.json() == {"detail": "Nie ma takiej partii w zbiorze."}


def test_the_logs_hold_neither_the_moves_nor_the_number(client, caplog):
    caplog.set_level(logging.DEBUG)

    report(client, ["Nc3", "d6"], number=OTHER_NUMBER)
    report(client, ["Nc3", "d6", "Qh7"], number=OTHER_NUMBER)
    client.post(ROUTE, json=body(number=str(OTHER_NUMBER), moves=["Nc3", 6]))

    for secret in ("Nc3", "b1c3", "d6", "Qh7", str(OTHER_NUMBER)):
        assert secret not in caplog.text


def test_the_origin_of_the_extension_is_accepted_without_cors_headers(client):
    response = report(client, ["e4"], origin=EXTENSION_ORIGIN)

    assert response.status_code == 204
    assert not [name for name in response.headers if name.lower().startswith("access-control")]
    assert held(client) == (NUMBER, ["e2e4"])


@pytest.mark.parametrize(
    "sent",
    [body(), body(moves=["e5"]), ["d4"]],
    ids=["legal", "illegal", "no object"],
)
def test_the_route_is_not_there_when_the_configuration_turns_it_off(config_data, start, sent):
    config_data["engine"]["prepare_games_in_progress"] = False
    client = start()

    response = client.post(ROUTE, json=sent, headers={"origin": EXTENSION_ORIGIN})

    assert response.status_code == 404
    assert held(client) is None


# Sending the game once it is over (4.4).


def send(client: TestClient, number: int = NUMBER) -> httpx.Response:
    url = f"https://www.chess.com/game/live/{number}"
    return client.post("/api/games/import", json={"url": url})


def test_the_import_of_the_game_ends_it(client):
    report(client, ["c4", "d6"])

    assert send(client).status_code == 201

    assert held(client) is None


def test_the_import_of_a_game_that_is_stored_ends_it(client):
    send(client)
    report(client, ["c4", "d6"])

    assert send(client).status_code == 200

    assert held(client) is None


@pytest.mark.parametrize(
    ("reply", "status"),
    [
        (httpx.Response(500), 502),
        (httpx.Response(200, json={"game": {**page(NUMBER), "moveList": "ab"}}), 502),
        (httpx.Response(429), 429),
        (httpx.ConnectError("down"), 503),
    ],
    ids=["an error of chess.com", "unreadable moves", "a limit", "no network"],
)
def test_an_import_that_fails_ends_it_too(client, substitute, reply, status):
    substitute.pages[NUMBER] = reply
    report(client, ["c4", "d6"])

    assert send(client).status_code == status

    assert held(client) is None


def test_an_import_that_cannot_store_the_game_ends_it_too(client, monkeypatch):
    def refuse(self, games):
        raise DataFileError("Nie można zapisać pliku.")

    monkeypatch.setattr(GameStore, "add", refuse)
    report(client, ["c4", "d6"])

    assert send(client).status_code == 500

    assert held(client) is None


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(200, json={"game": {**page(NUMBER), "isFinished": False}}),
        httpx.Response(404, json=GAME_NOT_FOUND),
    ],
    ids=["not finished", "not found, as chess.com answers for a game that is on"],
)
def test_sending_the_game_while_it_is_on_keeps_it(client, substitute, reply):
    # Specification 7.
    substitute.pages[NUMBER] = reply
    report(client, ["c4", "d6"])

    assert send(client).status_code == 409

    assert held(client) == (NUMBER, ["c2c4", "d7d6"])


def test_the_import_of_another_game_keeps_it(client):
    report(client, ["d4"], number=OTHER_NUMBER)

    send(client)

    assert held(client) == (OTHER_NUMBER, ["d2d4"])

import threading

import chess
import httpx
import pytest
from fastapi.testclient import TestClient

from chess_analysis.config import load_config
from chess_analysis.web.app import create_app

OWN_ADDRESS = "http://127.0.0.1:8765"
TOKEN = "not-a-real-token-of-the-tests"


@pytest.fixture
def start(config_data, write_config, monkeypatch):
    """A client of the application whose explorer talks to `lichess`."""
    monkeypatch.setenv("LICHESS_TOKEN", TOKEN)
    config_data["explorer"]["request_interval_seconds"] = 0.001
    clients = []

    def start(lichess) -> TestClient:
        app = create_app(
            load_config(write_config(config_data)),
            explorer_transport=httpx.MockTransport(lichess),
        )
        client = TestClient(app, base_url=OWN_ADDRESS)
        client.__enter__()
        clients.append(client)
        return client

    yield start
    for client in clients:
        client.__exit__(None, None, None)


@pytest.fixture
def answering(explorer_fixture):
    """A stand-in for Lichess that gives one captured response and records requests."""

    def answer(name: str):
        def lichess(request: httpx.Request) -> httpx.Response:
            lichess.requests.append(request)
            return httpx.Response(200, json=explorer_fixture(name)["body"])

        lichess.requests = []
        return lichess

    return answer


def position_of(explorer_fixture, name: str) -> str:
    return explorer_fixture(name)["request"]["params"]["fen"]


def ask(client: TestClient, fen: str, **parameters):
    return client.get("/api/positions", params={"fen": fen, **parameters})


def test_position_has_its_legal_moves_and_statistics(start, answering, explorer_fixture):
    fen = position_of(explorer_fixture, "english_start")
    client = start(answering("english_start"))

    response = ask(client, fen)

    assert response.status_code == 200
    answer = response.json()
    assert set(answer) == {"fen", "legal_moves", "statistics", "error"}
    assert answer["fen"] == fen
    assert answer["error"] is None
    # Black has twenty moves after 1.c4.
    assert len(answer["legal_moves"]) == 20
    assert {
        "uci": "e7e5",
        "san": "e5",
        "fen": "rnbqkbnr/pppp1ppp/8/4p3/2P5/8/PP1PPPPP/RNBQKBNR w KQkq - 0 2",
    } in answer["legal_moves"]
    statistics = answer["statistics"]
    assert set(statistics) == {"games", "white", "draws", "black", "opening", "moves"}
    assert statistics["games"] == 42234672
    first = statistics["moves"][0]
    assert round(first.pop("share"), 3) == 0.434
    assert first == {
        "uci": "e7e5",
        "san": "e5",
        "games": 18317542,
        "white": 9390246,
        "draws": 680839,
        "black": 8246457,
        "opening": {"eco": "A20", "name": "English Opening: King's English Variation"},
    }


def test_castling_has_the_same_uci_in_moves_and_statistics(start, answering, explorer_fixture):
    client = start(answering("castling"))

    answer = ask(client, position_of(explorer_fixture, "castling")).json()

    legal = {move["uci"]: move["san"] for move in answer["legal_moves"]}
    assert legal["e1g1"] == "O-O"
    table = {move["uci"]: move["san"] for move in answer["statistics"]["moves"]}
    assert table["e1g1"] == "O-O"
    assert table.items() <= legal.items()


def test_position_without_games_has_an_empty_table(start, answering, explorer_fixture):
    client = start(answering("no_games"))

    answer = ask(client, position_of(explorer_fixture, "no_games")).json()

    assert answer["statistics"]["games"] == 0
    assert answer["statistics"]["moves"] == []
    assert answer["error"] is None
    assert answer["legal_moves"]


def test_finished_game_has_no_legal_moves(start, answering):
    mate = chess.Board()
    for san in ["f3", "e5", "g4", "Qh4#"]:
        mate.push_san(san)
    client = start(answering("no_games"))

    answer = ask(client, mate.fen()).json()

    assert answer["legal_moves"] == []


def test_repeated_question_is_answered_from_the_cache(start, answering, explorer_fixture):
    fen = position_of(explorer_fixture, "english_start")
    lichess = answering("english_start")
    client = start(lichess)

    first = ask(client, fen).json()
    second = ask(client, fen).json()

    assert second == first
    assert len(lichess.requests) == 1


def test_cache_only_question_never_reaches_lichess(start, answering, explorer_fixture):
    fen = position_of(explorer_fixture, "english_start")
    lichess = answering("english_start")
    client = start(lichess)

    unknown = ask(client, fen, cached_only=True).json()

    assert (unknown["statistics"], unknown["error"]) == (None, None)
    assert len(unknown["legal_moves"]) == 20
    assert lichess.requests == []

    fetched = ask(client, fen).json()

    assert ask(client, fen, cached_only=True).json() == fetched
    assert len(lichess.requests) == 1


def test_cache_only_question_does_not_wait_for_a_pending_request(
    start, explorer_fixture
):
    asked = threading.Event()
    release = threading.Event()
    released_in_time = []

    def lichess(request):
        asked.set()
        released_in_time.append(release.wait(timeout=10))
        return httpx.Response(200, json=explorer_fixture("english_start")["body"])

    client = start(lichess)
    pending = threading.Thread(
        target=ask, args=(client, position_of(explorer_fixture, "english_start"))
    )
    pending.start()
    try:
        assert asked.wait(timeout=10)

        answer = ask(client, position_of(explorer_fixture, "castling"), cached_only=True)

        assert answer.status_code == 200
        assert answer.json()["legal_moves"]
        assert released_in_time == []
    finally:
        release.set()
        pending.join(timeout=10)
    assert released_in_time == [True]


@pytest.mark.parametrize(
    ("reply", "kind", "message"),
    [
        (httpx.Response(401, text="refused"), "unauthorized", "token"),
        (httpx.ConnectError("no network"), "offline", "Brak połączenia"),
        (httpx.Response(503, text="down"), "failed", "503"),
    ],
)
def test_explorer_failure_leaves_the_board_usable(
    reply, kind, message, start, explorer_fixture
):
    def lichess(request):
        if isinstance(reply, Exception):
            raise reply
        return reply

    client = start(lichess)

    response = ask(client, position_of(explorer_fixture, "english_start"))

    assert response.status_code == 200
    answer = response.json()
    assert answer["statistics"] is None
    assert answer["error"]["kind"] == kind
    assert message in answer["error"]["message"]
    assert len(answer["legal_moves"]) == 20
    assert TOKEN not in response.text


def test_cached_position_is_answered_without_network(start, answering, explorer_fixture):
    fen = position_of(explorer_fixture, "english_start")
    online = ask(start(answering("english_start")), fen).json()

    def offline(request):
        raise httpx.ConnectError("no network")

    assert ask(start(offline), fen).json() == online


def test_token_comes_from_the_environment_and_stays_on_the_server(
    start, answering, explorer_fixture
):
    lichess = answering("english_start")
    client = start(lichess)

    response = ask(client, position_of(explorer_fixture, "english_start"))

    assert lichess.requests[0].headers["authorization"] == f"Bearer {TOKEN}"
    assert TOKEN not in response.text
    assert TOKEN not in str(response.headers)


def test_application_starts_without_a_token(start, answering, explorer_fixture, monkeypatch):
    monkeypatch.delenv("LICHESS_TOKEN")
    lichess = answering("english_start")
    client = start(lichess)

    answer = ask(client, position_of(explorer_fixture, "english_start")).json()

    assert client.get("/api/openings").status_code == 200
    assert answer["error"]["kind"] == "unauthorized"
    assert "LICHESS_TOKEN" in answer["error"]["message"]
    assert lichess.requests == []


@pytest.mark.parametrize(
    "fen",
    [
        "",
        "not a position",
        "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR x KQkq - 0 1",
        # No kings.
        "8/8/8/8/8/8/8/8 w - - 0 1",
        # The side that is not to move is in check.
        "4k3/4R3/8/8/8/8/8/4K3 w - - 0 1",
    ],
)
def test_invalid_position_is_rejected(fen, start, answering):
    lichess = answering("english_start")
    client = start(lichess)

    response = ask(client, fen)

    assert response.status_code == 422
    assert "FEN" in response.json()["detail"]
    assert lichess.requests == []


def test_position_is_required(start, answering):
    assert start(answering("english_start")).get("/api/positions").status_code == 422

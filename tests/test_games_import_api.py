"""Sending a finished game from its chess.com page (finished game import specification 4.2-4.4).

The games come from tests/data/chess_com_game_page; the expected stored game is the
record of the monthly archive for the same game.
"""

import copy
import logging
import threading
from datetime import UTC, datetime

import chess
import httpx
import pytest
from chess_com_substitute import USERNAME, ChessComSubstitute, archive_game
from claude_substitute import ClaudeSubstitute
from engine_substitute import Answering, processes  # noqa: F401  (`processes` is a fixture)
from fastapi.testclient import TestClient
from game_page_samples import archive, page, standard_user_games
from repertoire_fakes import Lichess
from served_app import events_of, serve, wait_for  # noqa: F401  (`serve` is a fixture)

from chess_analysis.config import load_config
from chess_analysis.game_analysis.analysis_queue import AnalysisQueue
from chess_analysis.game_analysis.game_moves import read_game
from chess_analysis.game_collection.games import GameSummary, select_games
from chess_analysis.game_collection.storage import GameStore
from chess_analysis.repertoire.storage import DataFileError
from chess_analysis.web.app import create_app
from chess_analysis.web.local_only import EXTENSION_ORIGIN

OWN_ADDRESS = "http://127.0.0.1:8765"
# A short game of the user (1. c4 d6 2. Nc3, English Opening), won by resignation.
SENT = 900000000011
# A long game of the user.
LONG = 900000000008
# Games of two public players: one that ended by 50 moves, and one of Chess960.
FOREIGN = 900000000009
CHESS960 = 900000000015
NOT_FINISHED = "Partia jeszcze trwa. Wyślij ją po zakończeniu."
ONLY_STANDARD = "Zbiór przyjmuje tylko standardowe szachy od zwykłej pozycji"
NO_MOVES = "Nie udało się odczytać ruchów partii z chess.com"
# The opponents of the sample games, whom no message and no log may name.
OPPONENTS = ("Opponent", "OpponentWhite", "OpponentBlack")


def address(number: int) -> str:
    return f"https://www.chess.com/game/live/{number}"


def answer(game: dict) -> httpx.Response:
    return httpx.Response(200, json={"game": game})


def changed(number: int, **changes) -> dict:
    return {**copy.deepcopy(page(number)), **changes}


def expected_game(number: int):
    """The game as the archive's record makes it."""
    [game] = select_games([archive(number)], USERNAME).games
    return game


@pytest.fixture
def substitute() -> ChessComSubstitute:
    substitute = ChessComSubstitute()
    for number in [*standard_user_games(), FOREIGN, CHESS960]:
        substitute.pages[number] = answer(page(number))
    return substitute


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


def send(client: TestClient, url: str, **headers) -> httpx.Response:
    return client.post("/api/games/import", json={"url": url}, headers=headers)


@pytest.mark.parametrize("number", standard_user_games())
def test_a_game_is_stored_with_the_fields_moves_and_clocks_of_the_archive(
    number, start, substitute, store
):
    expected = expected_game(number)

    response = send(start(), address(number))

    assert response.status_code == 201
    assert response.json() == {"uuid": expected.uuid, "added": True}
    stored = store.game(expected.uuid)
    # The opening is the application's, not the archive's.
    fields = set(GameSummary.model_fields) - {"opening_id"}
    assert stored.model_dump(include=fields) == expected.model_dump(include=fields)
    made, reported = read_game(stored.pgn), read_game(expected.pgn)
    assert made.complete
    assert [played.move for played in made.moves] == [played.move for played in reported.moves]
    assert [played.clock for played in made.moves] == pytest.approx(
        [played.clock for played in reported.moves], abs=0.1
    )
    assert substitute.asked_pages() == [number]


def test_one_request_goes_to_the_page_with_the_user_agent_of_the_synchronisation(
    start, substitute, config_data
):
    send(start(), address(SENT))

    [request] = [r for r in substitute.requests if r.url.path.startswith("/callback/")]
    assert str(request.url) == f"https://www.chess.com/callback/live/game/{SENT}"
    assert request.headers["User-Agent"] == config_data["chess_com"]["user_agent"]


def test_the_stored_game_is_listed_and_can_be_reviewed(start):
    client = start()
    uuid = send(client, address(SENT)).json()["uuid"]

    listed = client.get("/api/games").json()["games"]
    reviewed = client.get(f"/api/games/{uuid}").json()

    assert [game["uuid"] for game in listed] == [uuid]
    assert [move["san"] for move in reviewed["moves"]] == ["c4", "d6", "Nc3"]
    assert (reviewed["color"], reviewed["result"], reviewed["opening_id"]) == (
        "white",
        "win",
        "english",
    )


@pytest.mark.parametrize(
    "form",
    [
        "https://www.chess.com/game/live/{}/",
        "https://www.chess.com/game/{}?username=x",
        "https://www.chess.com/analysis/game/live/{}/review",
        "https://www.chess.com/live/game/{}#ply=3",
    ],
)
def test_a_game_that_is_stored_is_found_without_asking_chess_com(form, start, substitute):
    client = start()
    first = send(client, address(SENT)).json()
    substitute.requests.clear()

    again = send(client, form.format(SENT))

    assert again.status_code == 200
    assert again.json() == {"uuid": first["uuid"], "added": False}
    assert substitute.asked_pages() == []


def test_a_game_that_the_archive_brought_is_found_without_asking_chess_com(
    start, substitute, store
):
    store.add([expected_game(SENT)])

    response = send(start(), address(SENT))

    assert response.status_code == 200
    assert response.json() == {"uuid": expected_game(SENT).uuid, "added": False}
    assert substitute.asked_pages() == []


def test_a_stored_game_is_found_by_its_address_whatever_its_other_data(
    start, substitute, store
):
    stored = expected_game(SENT)
    other = stored.model_copy(update={"white": stored.white.model_copy(update={"rating": 1})})
    store.add([other])

    response = send(start(), address(SENT))

    assert response.json() == {"uuid": stored.uuid, "added": False}
    assert substitute.asked_pages() == []
    assert store.game(stored.uuid).white.rating == 1


def refusals() -> dict:
    """Each way that sending a game is refused: the game, what chess.com answers, the status
    and the start of the message.
    """
    in_progress = changed(SENT, isFinished=False)
    no_flag = changed(SENT)
    del no_flag["isFinished"]
    shape = "Odpowiedź chess.com o stronie partii ma nieoczekiwany kształt."
    return {
        "a game that is on": (SENT, answer(in_progress), 409, NOT_FINISHED),
        "an answer without the flag": (SENT, answer(no_flag), 409, NOT_FINISHED),
        "a game that chess.com does not know": (
            SENT,
            httpx.Response(404, json={"message": "Game is not found."}),
            409,
            "Partia jeszcze trwa albo chess.com jej nie zna. Wyślij ją po zakończeniu.",
        ),
        "a game of other players": (
            FOREIGN,
            answer(page(FOREIGN)),
            422,
            f"To nie jest partia konta {USERNAME}",
        ),
        "other rules": (CHESS960, answer(page(CHESS960)), 422, ONLY_STANDARD),
        "unreadable moves": (SENT, answer(changed(SENT, moveList="ab")), 502, NO_MOVES),
        "another number of plies": (SENT, answer(changed(SENT, plyCount=9)), 502, NO_MOVES),
        "an unknown end": (SENT, answer(changed(SENT, gameEndReason="abducted")), 502, NO_MOVES),
        "a page of another shape": (SENT, httpx.Response(200, json={"game": 5}), 502, shape),
        "a page that is no json": (SENT, httpx.Response(200, text="<html>"), 502, shape),
        "a field of another type": (SENT, answer(changed(SENT, endTime="yesterday")), 502, shape),
        "another 404": (
            SENT,
            httpx.Response(404, json={"message": "Not here."}),
            502,
            "chess.com odpowiedział statusem 404.",
        ),
        "an error of chess.com": (
            SENT,
            httpx.Response(500),
            502,
            "chess.com odpowiedział statusem 500.",
        ),
        "no network": (
            SENT,
            httpx.ConnectError("down"),
            503,
            "Brak połączenia z chess.com (ConnectError).",
        ),
        "a limit of requests": (
            SENT,
            httpx.Response(429),
            429,
            "chess.com ogranicza liczbę zapytań (429).",
        ),
    }


@pytest.mark.parametrize("case", refusals().keys())
def test_a_refused_game_leaves_the_collection_as_it_was(case, start, substitute, store):
    number, reply, status, message = refusals()[case]
    substitute.pages[number] = reply

    response = send(start(), address(number))

    assert response.status_code == status
    assert response.json()["detail"].startswith(message)
    assert list(response.json()) == ["detail"]
    assert store.games() == []
    assert substitute.asked_pages() == [number]


def test_a_game_that_is_on_gets_no_moves_and_no_evaluation_in_the_answer(start, substitute, store):
    substitute.pages[SENT] = answer(changed(SENT, isFinished=False))

    response = send(start(), address(SENT))

    assert response.status_code == 409
    assert response.json() == {"detail": NOT_FINISHED}
    assert page(SENT)["moveList"] not in response.text
    assert store.games() == []


@pytest.fixture
def seen(monkeypatch) -> dict[str, list[str]]:
    """The games that the queue is given to prepare and to analyse first, in a started app."""
    seen: dict[str, list[str]] = {"prepared": [], "first": []}
    prepared, first = AnalysisQueue.prepared, AnalysisQueue.analyse_first

    def record_prepared(self, game):
        seen["prepared"].append(game.uuid)
        return prepared(self, game)

    def record_first(self, uuid):
        seen["first"].append(uuid)
        return first(self, uuid)

    monkeypatch.setattr(AnalysisQueue, "prepared", record_prepared)
    monkeypatch.setattr(AnalysisQueue, "analyse_first", record_first)
    return seen


def test_a_game_that_is_on_is_neither_prepared_nor_queued(start, substitute, seen):
    substitute.pages[SENT] = answer(changed(SENT, isFinished=False))

    send(start(), address(SENT))

    assert seen == {"prepared": [], "first": []}


def test_a_sent_game_is_prepared_and_queued_before_the_others(start, seen):
    send(start(), address(SENT))

    uuid = expected_game(SENT).uuid
    assert seen == {"prepared": [uuid], "first": [uuid]}


def test_a_game_that_is_found_stored_is_not_queued_again(start, seen):
    client = start()
    send(client, address(SENT))
    seen["first"].clear()

    send(client, address(SENT))

    assert seen["first"] == []


def test_a_game_that_failed_to_store_is_refused_with_500(start, monkeypatch):
    client = start()

    def refuse(self, games):
        raise DataFileError("Nie można zapisać pliku 2026-11.json.")

    monkeypatch.setattr(GameStore, "add", refuse)

    response = send(client, address(SENT))

    assert response.status_code == 500
    assert response.json() == {"detail": "Nie można zapisać pliku 2026-11.json."}


def test_nothing_of_an_answer_is_kept_so_a_game_is_asked_for_each_time(start, substitute):
    client = start()
    substitute.pages[SENT] = answer(changed(SENT, isFinished=False))
    assert send(client, address(SENT)).status_code == 409

    substitute.pages[SENT] = answer(page(SENT))
    again = send(client, address(SENT))

    assert again.status_code == 201
    assert substitute.asked_pages() == [SENT, SENT]


@pytest.mark.parametrize(
    "url",
    [
        "",
        "not an address",
        "http://www.chess.com/game/live/900000000011",
        "https://chess.com/game/live/900000000011",
        "https://www.chess.com/game/daily/900000000011",
        "https://www.chess.com/game/live/900000000011/analysis",
        "https://www.chess.com/live#g=900000000011",
        "https://www.chess.com/game/live/0900000000011",
        "https://evil.example/https://www.chess.com/game/live/900000000011",
    ],
)
def test_an_address_that_is_no_game_page_is_refused_without_a_request(url, start, substitute):
    response = send(start(), url)

    assert response.status_code == 422
    assert response.json() == {"detail": "To nie jest adres partii na żywo z chess.com"}
    assert substitute.asked_pages() == []


def test_a_request_without_an_address_is_refused(start):
    assert start().post("/api/games/import", json={}).status_code == 422


def test_two_games_sent_at_once_are_stored_once(start, substitute, store):
    substitute.page_delay = 0.3
    client = start()
    results: list[httpx.Response] = []

    def send_it() -> None:
        results.append(send(client, address(SENT)))

    threads = [threading.Thread(target=send_it) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)

    assert sorted(response.status_code for response in results) == [200, 201]
    assert {response.json()["uuid"] for response in results} == {expected_game(SENT).uuid}
    assert sorted(response.json()["added"] for response in results) == [False, True]
    assert [game.uuid for game in store.games()] == [expected_game(SENT).uuid]
    assert substitute.asked_pages() == [SENT]


OLD_MONTH = {"year": 2025, "month": 3}


def test_a_limit_of_chess_com_for_a_game_page_pauses_the_synchronisation_too(start, substitute):
    substitute.pages[SENT] = httpx.Response(429)
    client = start()
    assert send(client, address(SENT)).status_code == 429
    asked = list(substitute.requests)

    fetched = client.post("/api/games/months", json=OLD_MONTH)

    assert fetched.status_code == 429
    assert substitute.requests == asked


def test_a_limit_of_chess_com_for_the_archive_pauses_the_import_too(start, substitute):
    substitute.month_replies["2025-03"] = httpx.Response(429)
    client = start()
    assert client.post("/api/games/months", json=OLD_MONTH).status_code == 429
    asked = list(substitute.requests)

    response = send(client, address(SENT))

    assert response.status_code == 429
    assert "Następne najwcześniej za" in response.json()["detail"]
    assert substitute.requests == asked


def test_neither_messages_nor_logs_name_a_player_but_the_user(start, substitute, caplog):
    caplog.set_level(logging.DEBUG)
    client = start()
    texts = []
    for number, reply, status, _ in refusals().values():
        # The pause that a 429 starts would refuse the rest.
        if status != 429:
            substitute.pages[number] = reply
            texts.append(send(client, address(number)).text)
    substitute.pages[LONG] = answer(page(LONG))
    # One sent game that is stored, and the same again.
    texts.append(send(client, address(LONG)).text)
    texts.append(send(client, address(LONG)).text)

    assert len(texts) == len(refusals()) + 1
    assert "Opponent" in page(LONG)["pgnHeaders"]["Black"] + page(LONG)["pgnHeaders"]["White"]
    for opponent in OPPONENTS:
        assert opponent not in caplog.text
        assert not [text for text in texts if opponent in text]


# The extension's own Origin (specification 4.3).


def test_the_origin_of_the_extension_is_accepted_for_the_import(start, store):
    response = send(start(), address(SENT), origin=EXTENSION_ORIGIN)

    assert response.status_code == 201
    assert store.game(expected_game(SENT).uuid) is not None


def test_the_answer_needs_no_cors_headers(start):
    response = send(start(), address(SENT), origin=EXTENSION_ORIGIN)

    assert not [name for name in response.headers if name.lower().startswith("access-control")]


# A sent game in the running application, with the substitute engine.


@pytest.fixture
def engine(processes):  # noqa: F811
    answering = Answering(processes)
    answering.start()
    yield answering
    answering.stop()


@pytest.fixture
def running(serve, substitute, engine, monkeypatch, config_data):  # noqa: F811
    """The running application on the substitute engine, explorer and chess.com."""
    monkeypatch.setenv("LICHESS_TOKEN", "token-of-the-test")
    config_data["explorer"]["request_interval_seconds"] = 0.001

    def running() -> httpx.Client:
        client = serve(
            ClaudeSubstitute(),
            explorer_transport=httpx.MockTransport(Lichess()),
            chess_com_transport=httpx.MockTransport(substitute),
        )
        wait_for(lambda: client.get("/api/games").json()["sync"]["checked_at"] is not None)
        return client

    return running


def state_of(client: httpx.Client, uuid: str) -> str:
    return client.get(f"/api/games/{uuid}").json()["analysis_state"]


def test_the_sent_game_is_announced_with_its_opening(running):
    client = running()

    with client.stream("GET", "/api/games/events") as response:
        events = events_of(response.iter_lines())
        assert next(events)[0] == "sync_status"
        sent = client.post("/api/games/import", json={"url": address(SENT)})
        name, added = next(events)

    assert (name, added["uuid"], added["opening_id"], added["analysis_state"]) == (
        "game_added",
        sent.json()["uuid"],
        "english",
        "queued",
    )


def test_a_sent_game_is_analysed_before_the_queued_ones_and_the_running_one_goes_on(
    running, engine, processes, store  # noqa: F811
):
    older, newer = (
        archive_game(number, ended=datetime(2026, 12, number, 12, tzinfo=UTC))
        | {"pgn": f"1. {moves} *"}
        for number, moves in ((1, "d4 d5"), (2, "e4 e5"))
    )
    store.add(select_games([older, newer], USERNAME).games)
    engine.paused.set()
    client = running()
    # The newest game is in analysis, and holds its first search.
    wait_for(lambda: not processes.searches.empty())
    sent = client.post("/api/games/import", json={"url": address(SENT)}).json()["uuid"]

    engine.paused.clear()

    wait_for(
        lambda: all(
            state_of(client, uuid) == "ready" for uuid in (older["uuid"], newer["uuid"], sent)
        )
    )

    def after(*moves: str) -> str:
        board = chess.Board()
        for move in moves:
            board.push_san(move)
        return board.epd()

    order = engine.positions
    assert (
        order.index(after("e4", "e5"))
        < order.index(after("c4", "d6", "Nc3"))
        < order.index(after("d4", "d5"))
    )


def test_the_archive_that_brings_the_sent_game_replaces_its_data_and_keeps_the_analysis(
    running, substitute
):
    client = running()
    sent = client.post("/api/games/import", json={"url": address(SENT)}).json()["uuid"]
    wait_for(lambda: state_of(client, sent) == "ready")
    analysed = client.get(f"/api/games/{sent}").json()
    # The archive reports the same game, with another rating than the page's.
    reported = archive(SENT) | {"white": {**archive(SENT)["white"], "rating": 1050}}
    substitute.months["2026-11"] = [reported]

    fetched = client.post("/api/games/months", json={"year": 2026, "month": 11})

    assert fetched.json()["added"] == 0
    listed = client.get("/api/games").json()["games"]
    assert [game["uuid"] for game in listed] == [sent]
    after = client.get(f"/api/games/{sent}").json()
    assert after["white"]["rating"] == 1050
    assert after["pgn"] == reported["pgn"]
    for kept in ("analysis_state", "moves", "positions", "opening_id", "variant_key"):
        assert after[kept] == analysed[kept]

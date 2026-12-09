"""The positions of the game in progress are analysed ahead of the analysis of the finished
game (game preparation specification 4.3, 7).

The moves go in through their route, and the substitute engine tells what was searched. The
sent game is one of tests/data/chess_com_game_page.
"""

import json
import logging
import threading
import time

import chess
import httpx
import pytest
from analysis_fakes import BothDatabases
from chess_com_substitute import USERNAME, ChessComSubstitute
from engine_substitute import (  # noqa: F401  (`processes` is a fixture)
    WAIT_SECONDS,
    Answering,
    SubstituteSearch,
    processes,
)
from fastapi.testclient import TestClient
from game_page_samples import archive, moves_of, page
from served_app import wait_for

from chess_analysis.config import load_config
from chess_analysis.engine import Abandonment, Engine
from chess_analysis.game_analysis.analyser import GameAnalyser
from chess_analysis.game_analysis.game_moves import read_san_moves
from chess_analysis.game_analysis.position_preparation import PositionPreparation
from chess_analysis.game_collection import game_in_progress
from chess_analysis.game_collection.events import GameFeed
from chess_analysis.game_collection.games import select_games
from chess_analysis.web.app import create_app

OWN_ADDRESS = "http://127.0.0.1:8765"
ROUTE = "/api/games/in-progress"
# A game of the user of 41 moves.
NUMBER = 900000000007
OTHER_NUMBER = 987654321987


def san_moves(number: int = NUMBER) -> list[str]:
    board = chess.Board()
    played = []
    for move in moves_of(archive(number)["pgn"]):
        played.append(board.san(move))
        board.push(move)
    return played


def positions_of(moves: list[str]) -> list[str]:
    """The positions that the engine has to search: from the initial one to the last, but
    not one without a legal move.
    """
    board = chess.Board()
    positions = [board.epd()]
    for san in moves:
        board.push_san(san)
        if any(board.legal_moves):
            positions.append(board.epd())
    return positions


def rate(board: chess.Board) -> int:
    """Centipawns that differ between positions, so that the moves of a game get losses."""
    return board.legal_moves.count() * 37 % 400 - 200


@pytest.fixture
def substitute() -> ChessComSubstitute:
    substitute = ChessComSubstitute()
    substitute.pages[NUMBER] = httpx.Response(200, json={"game": page(NUMBER)})
    return substitute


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
def answering(processes):  # noqa: F811
    """An engine that answers every search by itself."""
    answering = Answering(processes, rate)
    answering.start()
    yield answering
    answering.stop()


def report(client: TestClient, moves: list[str], number: int = NUMBER) -> None:
    response = client.post(ROUTE, json={"number": str(number), "moves": moves})
    assert response.status_code == 204


def send(client: TestClient) -> str:
    """Send the finished game; its `uuid`."""
    url = f"https://www.chess.com/game/live/{NUMBER}"
    response = client.post("/api/games/import", json={"url": url})
    assert response.status_code == 201, response.text
    return response.json()["uuid"]


def review_once_ready(client: TestClient, uuid: str) -> dict:
    wait_for(lambda: client.get(f"/api/games/{uuid}").json()["analysis_state"] == "ready")
    return client.get(f"/api/games/{uuid}").json()


def stored_analyses(data_dir) -> list:
    return sorted((data_dir / "cache" / "engine").glob("*.json"))


def answer(search: SubstituteSearch) -> None:
    move = min(search.board.legal_moves, key=chess.Move.uci)
    search.report(search.limit.depth, (move.uci(), 0))
    search.end()


def nothing_more_is_searched(processes) -> bool:  # noqa: F811
    time.sleep(0.2)
    return processes.searches.empty()


def test_every_position_of_the_reported_moves_goes_to_the_engine_s_cache(
    start, answering, config_data, tmp_path, monkeypatch
):
    announced = []
    monkeypatch.setattr(GameFeed, "publish", lambda self, name, data: announced.append(name))
    client = start()
    moves = san_moves()[:40]

    report(client, moves)

    wait_for(lambda: len(stored_analyses(tmp_path / "data")) == 41)
    # One search per position, from the initial one, as deep as the analysis of a game.
    assert answering.positions == positions_of(moves)
    depth = config_data["games"]["analysis_depth"]
    assert depth != config_data["engine"]["analysis_depth"]
    assert {(search.limit.depth, search.count) for search in answering.searched} == {(depth, 1)}
    # Nothing shows what was found (2.1).
    assert client.get("/api/games").json()["games"] == []
    # The synchronisation announces its own checks.
    assert set(announced) <= {"sync_status"}


def test_the_analysis_of_the_finished_game_searches_nothing_that_was_prepared(
    start, answering, config_data, tmp_path
):
    moves = san_moves()
    config_data["data_dir"] = str(tmp_path / "unprepared")
    client = start()
    unprepared = review_once_ready(client, send(client))
    first_lines = [search for search in answering.searched if search.count == 1]
    second_lines = len(answering.searched) - len(first_lines)
    assert len(first_lines) == len(positions_of(moves))
    assert second_lines > 0
    client.__exit__(None, None, None)

    config_data["data_dir"] = str(tmp_path / "prepared")
    client = start()
    report(client, moves)
    wait_for(lambda: len(stored_analyses(tmp_path / "prepared")) == len(positions_of(moves)))
    before = len(answering.searched)
    prepared = review_once_ready(client, send(client))

    assert [search.count for search in answering.searched[before:]] == [2] * second_lines
    # The same moves, categories and evaluations as without the preparation.
    assert prepared == unprepared


def test_the_next_move_does_not_end_the_search_that_runs(start, processes):  # noqa: F811
    client = start()
    report(client, ["e4", "e5"])
    first = processes.next_search()

    report(client, ["e4", "e5", "Nf3"])

    assert not first.stopped.is_set()
    searched = [first]
    answer(first)
    for _ in range(3):
        searched.append(processes.next_search())
        answer(searched[-1])
    assert [search.board.epd() for search in searched] == positions_of(["e4", "e5", "Nf3"])
    assert nothing_more_is_searched(processes)


CHANGES = {
    "a move taken back": lambda client: report(client, ["e4", "c5"]),
    "another game": lambda client: report(client, ["d4", "d5"], number=OTHER_NUMBER),
    "a game too short to analyse": lambda client: report(client, ["d4"], number=OTHER_NUMBER),
    "the import of the game": send,
    # By the application's own timer, which the test makes short.
    "no report for too long": lambda client: None,
}


@pytest.mark.parametrize("change", CHANGES.keys())
def test_the_search_of_a_position_that_is_not_wanted_any_more_ends_and_stores_nothing(
    start, processes, tmp_path, monkeypatch, change  # noqa: F811
):
    if change == "no report for too long":
        monkeypatch.setattr(game_in_progress, "ABANDONED_AFTER_SECONDS", 1)
    client = start()
    report(client, ["e4", "e5"])
    for _ in range(2):
        answer(processes.next_search())
    running = processes.next_search()

    CHANGES[change](client)

    assert running.stopped.wait(WAIT_SECONDS)
    assert len(stored_analyses(tmp_path / "data")) == 2


def test_the_new_moves_are_prepared_after_a_move_is_taken_back(
    start, processes  # noqa: F811
):
    client = start()
    report(client, ["e4", "e5"])
    for _ in range(2):
        answer(processes.next_search())
    processes.next_search()

    report(client, ["e4", "c5"])

    # The two first positions are in the cache.
    assert processes.next_search().board.epd() == positions_of(["e4", "c5"])[-1]


@pytest.mark.parametrize("moves", [[], ["e4"]], ids=["no ply", "one ply"])
def test_fewer_than_2_plies_start_no_search(start, processes, moves):  # noqa: F811
    client = start()

    report(client, moves)

    assert nothing_more_is_searched(processes)


def test_the_preparation_waits_while_deferrable_analyses_are_held_back(
    processes, config_data, write_config  # noqa: F811
):
    config = load_config(write_config(config_data))
    engine = Engine(config.engine, config.data_dir)
    preparation = PositionPreparation(analyser_on(engine, config))
    try:
        with engine.holding_back_deferrable():
            preparation.prepare(read_san_moves(["e4", "e5"]))
            assert nothing_more_is_searched(processes)

        answer(processes.next_search())
    finally:
        preparation.close()
        engine.close()


def test_a_failed_preparation_is_logged_without_the_game_and_the_next_list_is_prepared(
    start, processes, caplog  # noqa: F811
):
    caplog.set_level(logging.INFO)
    client = start()
    report(client, ["Nc3", "d6"], number=OTHER_NUMBER)

    processes.next_search().fail()

    wait_for(lambda: "(2 półruchów)" in caplog.text)
    for secret in ("Nc3", "b1c3", "d6", str(OTHER_NUMBER), chess.STARTING_BOARD_FEN):
        assert secret not in caplog.text
    report(client, ["Nc3", "d6", "e4"], number=OTHER_NUMBER)
    assert processes.next_search().board.epd() == chess.Board().epd()


def test_a_failed_preparation_names_the_class_of_the_cause_and_not_its_message(
    start, processes, caplog  # noqa: F811
):
    caplog.set_level(logging.INFO)
    client = start()
    report(client, ["Nc3", "d6"], number=OTHER_NUMBER)

    message = f"no answer for {chess.STARTING_FEN} after Nc3"
    processes.next_search().fail(TimeoutError(message))

    wait_for(lambda: "(2 półruchów)" in caplog.text)
    warning = next(record for record in caplog.records if "(2 półruchów)" in record.getMessage())
    assert warning.levelno == logging.WARNING
    assert warning.getMessage().endswith(": EngineError <- TimeoutError")
    for secret in (message, "Nc3", chess.STARTING_BOARD_FEN):
        assert secret not in caplog.text


def test_closing_the_application_ends_the_preparation(
    config_data, write_config, processes  # noqa: F811
):
    app = create_app(load_config(write_config(config_data)))
    with TestClient(app, base_url=OWN_ADDRESS) as client:
        report(client, ["e4", "e5"])
        running = processes.next_search()

    assert running.stopped.is_set()
    assert "position-preparation" not in [thread.name for thread in threading.enumerate()]


def analyser_on(engine: Engine, config) -> GameAnalyser:
    return GameAnalyser(
        engine,
        BothDatabases(),
        config.openings,
        config.classification,
        config.repertoire,
        depth=config.games.analysis_depth,
    )


@pytest.mark.engine
def test_stockfish_s_analysis_of_the_game_finds_the_prepared_positions(
    start, config_data, write_config, stockfish_path, tmp_path
):
    config_data["engine"]["path"] = str(stockfish_path)
    config_data["engine"]["background"] = {"threads": 1, "hash_mb": 16, "processes": 1}
    config_data["games"]["analysis_depth"] = 8
    client = start()
    moves = san_moves()[:6]

    report(client, moves)

    wait_for(lambda: len(stored_analyses(tmp_path / "data")) == 7)
    prepared = {path: path.stat().st_mtime_ns for path in stored_analyses(tmp_path / "data")}
    keys = [json.loads(path.read_text(encoding="utf-8"))["key"] for path in prepared]
    assert {(key["depth"], key["lines"]) for key in keys} == {(8, 1)}
    config = load_config(write_config(config_data))
    record = archive(NUMBER) | {"pgn": chess.Board().variation_san(read_san_moves(moves)) + " *"}
    [game] = select_games([record], USERNAME).games
    engine = Engine(config.engine, config.data_dir)
    try:
        analysis = analyser_on(engine, config).analyse(
            game, Abandonment(), lambda done, total: None
        )
    finally:
        engine.close()

    assert analysis.analysis.state == "ready"
    # A search writes its file, so an unchanged one was found, not searched again.
    assert {path: path.stat().st_mtime_ns for path in prepared} == prepared
    added = set(stored_analyses(tmp_path / "data")) - prepared.keys()
    assert all(json.loads(path.read_text(encoding="utf-8"))["key"]["lines"] == 2 for path in added)

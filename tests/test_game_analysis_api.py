"""The analysis of the games in the running application (games specification 4.9 and 6.1).

Tests marked `engine` run the real Stockfish.
"""

import json
from datetime import UTC, datetime
from pathlib import Path

import chess
import httpx
import pytest
from chess_com_substitute import USERNAME, ChessComSubstitute, archive_game
from claude_substitute import ClaudeSubstitute
from engine_substitute import Answering, processes  # noqa: F401  (`processes` is a fixture)
from repertoire_fakes import CARO_KANN, ENGLISH, Lichess, board_after
from repertoire_samples import mistake, repertoire, variant
from served_app import events_of, serve, wait_for  # noqa: F401  (`serve` is a fixture)

from chess_analysis.game_collection.games import select_games
from chess_analysis.game_collection.storage import GameStore
from chess_analysis.move_classification import CATEGORIES_VERSION
from chess_analysis.repertoire.model import OwnPosition
from chess_analysis.repertoire.storage import RepertoireStore

FIXTURE = Path(__file__).parent / "fixtures" / "chess_com" / "month_archive.json"
# 1.c4 e5 2.Nc3 a6: the opponent leaves the line of the sample repertoire.
ENGLISH_GAME = (
    "1. c4 {[%clk 0:02:59]} 1... e5 {[%clk 0:02:58]} 2. Nc3 {[%clk 0:02:55.5]} "
    "2... a6 {[%clk 0:02:50]} *"
)


def entry(number: int, pgn: str = ENGLISH_GAME, **facts) -> dict:
    return archive_game(number, ended=datetime(2025, 3, number, 12, tzinfo=UTC), **facts) | {
        "pgn": pgn
    }


def uuid(number: int) -> str:
    return archive_game(number)["uuid"]


@pytest.fixture
def store(tmp_path) -> GameStore:
    return GameStore(tmp_path / "data")


@pytest.fixture
def repertoires(tmp_path) -> RepertoireStore:
    return RepertoireStore(tmp_path / "data")


@pytest.fixture
def substitute() -> ChessComSubstitute:
    return ChessComSubstitute()


@pytest.fixture
def engine(processes):  # noqa: F811
    answering = Answering(processes)
    answering.start()
    yield answering
    answering.stop()


@pytest.fixture
def start(serve, substitute):  # noqa: F811
    """The running application on the data directory of the test."""

    def start() -> httpx.Client:
        return serve(
            ClaudeSubstitute(),
            explorer_transport=httpx.MockTransport(Lichess()),
            chess_com_transport=httpx.MockTransport(substitute),
        )

    return start


@pytest.fixture(autouse=True)
def explorer_token(monkeypatch, config_data) -> None:
    monkeypatch.setenv("LICHESS_TOKEN", "token-of-the-test")
    config_data["explorer"]["request_interval_seconds"] = 0.001


def stored(store: GameStore, *entries: dict) -> None:
    store.add(select_games(entries, USERNAME).games)


def get(client: httpx.Client, number: int) -> dict:
    response = client.get(f"/api/games/{uuid(number)}")
    assert response.status_code == 200, response.text
    return response.json()


def ready(client: httpx.Client, number: int) -> dict:
    wait_for(lambda: get(client, number)["analysis_state"] == "ready")
    return get(client, number)


def own_move(ply: int, after: str, san: str) -> OwnPosition:
    board = board_after(after)
    move = board.parse_san(san)
    return OwnPosition(
        ply=ply,
        recommended={"uci": move.uci(), "san": san},
        out_of_practice=False,
        chosen=None,
        loss=0.0,
        warning=False,
        candidates=(),
    )


def english(*mistakes, recommended: str = "Nc3"):
    """A line 1.c4 e5 2.Nc3 Nf6, recommending `recommended` after 1...e5."""
    line = variant("a", "e5 Nc3 Nf6", *mistakes)
    return repertoire(
        line.model_copy(update={"own_positions": (own_move(1, "c4 e5", recommended),)})
    )


def test_a_new_game_is_analysed_and_followed_on_the_stream(start, substitute, engine):
    client = start()
    wait_for(lambda: client.get("/api/games").json()["sync"]["checked_at"] is not None)
    substitute.months["2025-03"] = [entry(1)]

    with client.stream("GET", "/api/games/events") as response:
        events = events_of(response.iter_lines())
        next(events)
        client.post("/api/games/months", json={"year": 2025, "month": 3}).raise_for_status()

        name, added = next(events)
        assert (name, added["opening_id"], added["analysis_state"], added["error_counts"]) == (
            "game_added",
            "english",
            "queued",
            None,
        )
        assert next(events)[0] == "sync_status"
        progress = []
        while not progress or progress[-1]["analysis_state"] == "running":
            name, data = next(events)
            assert name == "analysis_progress"
            progress.append(data)

    assert [event["analysed_positions"] for event in progress] == [0, 1, 2, 3, 4, 5, None]
    assert progress[-1] == {
        "uuid": uuid(1),
        "analysis_state": "ready",
        "error_counts": {"miss": 0, "mistake": 0, "blunder": 0},
        "accuracy": {"white": 100, "black": 100},
        "chess_com_accuracy": None,
        "analysed_positions": None,
        "total_positions": None,
    }


def test_an_analysed_game_comes_with_its_moves_and_evaluations(store, start, engine):
    stored(store, entry(1))

    game = ready(start(), 1)

    assert game["pgn"] == ENGLISH_GAME
    assert (game["opening_id"], game["depth"], game["problem"]) == ("english", 16, None)
    # The stand-in explorer knows the position after 1.c4 e5.
    assert game["variant_key"] == "English Opening: King's English Variation"
    assert game["book_unknown"] is False
    assert [(move["uci"], move["san"], move["clock"]) for move in game["moves"]] == [
        ("c2c4", "c4", 179.0),
        ("e7e5", "e5", 178.0),
        ("b1c3", "Nc3", 175.5),
        ("a7a6", "a6", 170.0),
    ]
    assert [move["fen"] for move in game["moves"]][-1] == board_after("c4 e5 Nc3 a6").fen()
    assert all(move["category"] and move["loss"] == 0 for move in game["moves"])
    assert len(game["positions"]) == 5
    assert game["positions"][0] == {
        "score": {"cp": 0, "mate": None},
        "best": {"uci": "a2a3", "san": "a3"},
    }


def test_a_game_that_waits_has_its_moves_without_a_judgement(store, start, engine):
    engine.paused.set()
    stored(store, entry(1), entry(2))
    client = start()

    wait_for(lambda: get(client, 2)["analysis_state"] == "running")
    waiting = get(client, 1)

    assert waiting["analysis_state"] == "queued"
    assert [move["san"] for move in waiting["moves"]] == ["c4", "e5", "Nc3", "a6"]
    assert {(move["category"], move["loss"]) for move in waiting["moves"]} == {(None, None)}
    assert (waiting["positions"], waiting["depth"], waiting["error_counts"]) == ([], None, None)
    listed = client.get("/api/games").json()["games"]
    assert [game["analysis_state"] for game in listed] == ["running", "queued"]


def test_the_list_counts_the_user_s_errors(store, start, engine):
    # 1.e4 e5 2.Qh5 Nc6 3.Bc4 Nf6 4.d3: stored as analysed, with a category for each move.
    [game] = select_games(
        [entry(1, "1. e4 e5 2. Qh5 Nc6 3. Bc4 Nf6 4. d3 *", color="black")], USERNAME
    ).games
    categories = ["miss", "blunder", "blunder", "miss", "mistake", "blunder", "mistake"]
    analysis = {
        "state": "ready",
        "categories_version": CATEGORIES_VERSION,
        "depth": 16,
        "moves": [
            {"uci": "e2e4", "category": category, "loss": 0.3, "clock": None}
            for category in categories
        ],
    }
    store.add([type(game).model_validate(game.model_dump() | {"analysis": analysis})])

    [listed] = start().get("/api/games").json()["games"]

    assert listed["analysis_state"] == "ready"
    # Black's moves are the second, fourth and sixth.
    assert listed["error_counts"] == {"miss": 1, "mistake": 0, "blunder": 2}


def test_a_ready_analysis_comes_with_the_accuracy_of_both_sides(store, start, engine):
    # Example (e) of the accuracy specification: White gives up the game with 2.g4.
    [game] = select_games([entry(1, "1. e4 e5 2. g4 Nc6 *", color="black")], USERNAME).games
    analysis = {
        "state": "ready",
        "categories_version": CATEGORIES_VERSION,
        "depth": 16,
        "moves": [
            {"uci": move, "category": "good", "loss": 0, "clock": None}
            for move in ("e2e4", "e7e5", "g2g4", "b8c6")
        ],
        "positions": [
            {"cp": cp, "mate": None, "best": "a2a3"} for cp in (20, 20, 20, -300, -300)
        ],
    }
    store.add([type(game).model_validate(game.model_dump() | {"analysis": analysis})])
    # The other game stays without an analysis.
    engine.paused.set()
    stored(store, entry(2))
    client = start()
    wait_for(lambda: get(client, 2)["analysis_state"] == "running")

    waiting, analysed = client.get("/api/games").json()["games"]

    expected = {"white": pytest.approx(35.666, abs=0.001), "black": pytest.approx(100)}
    assert analysed["accuracy"] == expected
    assert get(client, 1)["accuracy"] == expected
    assert (waiting["accuracy"], get(client, 2)["accuracy"]) == (None, None)
    asked = client.post(f"/api/games/{uuid(1)}/analysis").json()
    assert (asked["analysis_state"], asked["accuracy"]) == ("queued", None)


def test_a_game_that_ends_by_mate_has_the_accuracy_of_both_sides(store, start, engine):
    # 1.f3 e5 2.g4 Qh4#: the last position has no evaluation.
    [game] = select_games([entry(1, "1. f3 e5 2. g4 Qh4# 0-1")], USERNAME).games
    evaluated = [{"cp": 0, "mate": None, "best": "a2a3"}] * 3
    analysis = {
        "state": "ready",
        "categories_version": CATEGORIES_VERSION,
        "depth": 16,
        "moves": [
            {"uci": move, "category": "good", "loss": 0, "clock": None}
            for move in ("f2f3", "e7e5", "g2g4", "d8h4")
        ],
        "positions": [
            *evaluated,
            {"cp": None, "mate": -1, "best": "d8h4"},
            {"cp": None, "mate": None, "best": None},
        ],
    }
    store.add([type(game).model_validate(game.model_dump() | {"analysis": analysis})])

    [listed] = start().get("/api/games").json()["games"]

    assert listed["accuracy"]["black"] == pytest.approx(100)
    # 2.g4 allows the mate, from an even position.
    assert listed["accuracy"]["white"] < 50


def test_the_departure_follows_the_repertoire_as_it_is_now(store, repertoires, start, engine):
    stored(store, entry(1))
    client = start()
    ready(client, 1)
    searches = len(engine.positions)
    assert get(client, 1)["departure"] is None

    repertoires.save(english())
    departure = get(client, 1)["departure"]

    assert (departure["kind"], departure["ply"], departure["move_number"]) == (
        "opponent_move",
        3,
        2,
    )
    assert departure["played"]["san"] == "a6"
    # The best move of the game's own analysis of the position after 2...a6.
    assert departure["reply_source"] == "analysis"
    assert [move["uci"] for move in departure["reply"]] == [
        get(client, 1)["positions"][4]["best"]["uci"]
    ]

    repertoires.save(english(mistake("c4 e5 Nc3", "a6", "g3 b5", share=0.1, loss=0.2)))
    departure = get(client, 1)["departure"]

    assert departure["reply_source"] == "punishment"
    assert [move["san"] for move in departure["reply"]] == ["g3", "b5"]

    repertoires.save(english(recommended="g3"))
    departure = get(client, 1)["departure"]

    assert (departure["kind"], departure["repertoire_move"]["san"]) == ("own_move", "g3")

    repertoires.set_choice("english", board_after("c4 e5"), chess.Move.from_uci("b1c3"))

    assert get(client, 1)["departure"]["kind"] == "opponent_move"
    # None of this analyses the game again.
    assert len(engine.positions) == searches


@pytest.mark.parametrize(
    "game",
    [
        # A game of no opening.
        entry(1, "1. e4 e5 2. Nf3 *"),
        # Of an opening that is not built.
        entry(1, "1. e4 c6 2. d4 *", color="black"),
        # Broken off after one move.
        entry(1, "1. c4 *"),
    ],
)
def test_a_game_without_a_repertoire_to_follow_has_no_departure(
    game, store, repertoires, start, engine
):
    repertoires.save(english())
    stored(store, game)
    client = start()
    wait_for(lambda: get(client, 1)["analysis_state"] in ("ready", "skipped"))

    assert get(client, 1)["departure"] is None


def test_a_game_of_an_opening_not_built_belongs_to_it(store, start, engine):
    stored(store, entry(1, "1. e4 c6 2. d4 *", color="black"))

    game = ready(start(), 1)

    assert game["opening_id"] == CARO_KANN.id != ENGLISH.id


def test_a_game_broken_off_is_listed_as_skipped(store, start, engine):
    stored(store, entry(1, "1. c4 *"))
    client = start()
    wait_for(lambda: get(client, 1)["opening_id"] == "english")

    game = get(client, 1)

    assert (game["analysis_state"], game["positions"]) == ("skipped", [])
    assert [move["san"] for move in game["moves"]] == ["c4"]
    response = client.post(f"/api/games/{uuid(1)}/analysis")
    assert (response.status_code, response.json()["analysis_state"]) == (202, "skipped")
    assert engine.positions == []


def test_an_analysis_of_earlier_rules_is_replaced_while_the_game_stays_ready(
    store, start, engine
):
    # Stored without a version of the rules, as the first rules did: White blundered once.
    [game] = select_games([entry(1, "1. e4 e5 *")], USERNAME).games
    analysis = {
        "state": "ready",
        "depth": 12,
        "moves": [
            {"uci": "e2e4", "category": "blunder", "loss": 0.3, "clock": None},
            {"uci": "e7e5", "category": "good", "loss": 0.0, "clock": None},
        ],
        "positions": [{"cp": 0, "mate": None, "best": "a2a3"}] * 3,
    }
    store.add([type(game).model_validate(game.model_dump() | {"analysis": analysis})])
    engine.paused.set()
    client = start()

    [listed] = client.get("/api/games").json()["games"]
    assert (listed["analysis_state"], listed["error_counts"]["blunder"]) == ("ready", 1)
    reviewed = get(client, 1)
    assert [move["category"] for move in reviewed["moves"]] == ["blunder", "good"]

    with client.stream("GET", "/api/games/events") as response:
        events = events_of(response.iter_lines())
        next(events)
        engine.paused.clear()
        name, told = next(event for event in events if event[0] == "analysis_progress")

    assert told == {
        "uuid": uuid(1),
        "analysis_state": "ready",
        "error_counts": {"miss": 0, "mistake": 0, "blunder": 0},
        "accuracy": {"white": 100, "black": 100},
        "chess_com_accuracy": None,
        "analysed_positions": None,
        "total_positions": None,
    }
    recalculated = get(client, 1)
    # Shallower than `games.analysis_depth` too, so it is now as deep as that.
    assert (recalculated["analysis_state"], recalculated["depth"]) == ("ready", 16)
    assert [move["category"] for move in recalculated["moves"]] == ["excellent", "excellent"]


def test_a_failed_analysis_states_why(store, start, engine):
    stored(store, entry(1, "1. e4 e5 2. Ke3 *"))
    client = start()
    wait_for(lambda: get(client, 1)["analysis_state"] == "failed")

    game = get(client, 1)

    assert "zapisu partii" in game["problem"]
    assert [move["san"] for move in game["moves"]] == ["e4", "e5"]


def test_a_game_can_be_analysed_again(store, start, engine):
    stored(store, entry(1))
    client = start()
    ready(client, 1)
    engine.paused.set()

    response = client.post(f"/api/games/{uuid(1)}/analysis")

    assert response.status_code == 202
    body = response.json()
    assert body["uuid"] == uuid(1)
    assert body["analysis_state"] in ("queued", "running", "ready")
    engine.paused.clear()
    ready(client, 1)


def test_there_is_no_analysis_of_a_game_outside_the_collection(start, engine):
    assert start().post(f"/api/games/{uuid(9)}/analysis").status_code == 404


def test_a_foreign_page_cannot_ask_for_an_analysis(store, start, engine):
    stored(store, entry(1))

    response = start().post(
        f"/api/games/{uuid(1)}/analysis", headers={"Origin": "http://elsewhere.example"}
    )

    assert response.status_code == 403


def test_choices_that_cannot_be_read_are_reported(
    store, repertoires, start, engine, tmp_path
):
    repertoires.save(english())
    stored(store, entry(1))
    client = start()
    ready(client, 1)
    broken = tmp_path / "data" / "choices" / "english.json"
    broken.parent.mkdir(parents=True, exist_ok=True)
    broken.write_text("half a fi", encoding="utf-8")

    response = client.get(f"/api/games/{uuid(1)}")

    assert response.status_code == 500
    assert "english.json" in response.json()["detail"]


@pytest.mark.engine
def test_a_real_game_is_analysed_by_the_real_engine(
    serve, store, repertoires, config_data, stockfish_path  # noqa: F811
):
    """The Caro-Kann game of the captured archive, in which the user plays Black."""
    config_data["engine"]["path"] = str(stockfish_path)
    config_data["games"]["analysis_depth"] = 10
    archive = json.loads(FIXTURE.read_text(encoding="utf-8"))["body"]["games"]
    [game] = select_games([archive[2]], USERNAME).games
    store.add([game])
    # The line leaves the game at Black's third move.
    line = variant("advance", "d4 d5 e5 c5", opening=CARO_KANN)
    own = own_move(1, "e4 c6 d4", "d5"), own_move(3, "e4 c6 d4 d5 e5", "c5")
    repertoires.save(
        repertoire(line.model_copy(update={"own_positions": own}), opening=CARO_KANN)
    )
    client = serve(ClaudeSubstitute(), explorer_transport=httpx.MockTransport(Lichess()))

    url = f"/api/games/{game.uuid}"
    wait_for(lambda: client.get(url).json()["analysis_state"] not in ("queued", "running"))
    analysed = client.get(url).json()

    assert analysed["analysis_state"] == "ready", analysed["problem"]
    # 38 half-moves, by the captured record.
    assert (len(analysed["moves"]), len(analysed["positions"])) == (38, 39)
    assert [move["clock"] for move in analysed["moves"][:3]] == [597.0, 596.4, 594.7]
    assert all(move["category"] for move in analysed["moves"])
    assert all(0 <= move["loss"] <= 1 for move in analysed["moves"])
    assert all(position["score"] and position["best"] for position in analysed["positions"][:-1])
    departure = analysed["departure"]
    assert (departure["kind"], departure["move_number"]) == ("own_move", 3)
    assert (departure["played"]["san"], departure["repertoire_move"]["san"]) == ("Bf5", "c5")

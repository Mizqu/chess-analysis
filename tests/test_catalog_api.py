"""The variants of the catalog and the user's games in them (specification 4.13 and 4.14)."""

from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from chess_com_substitute import USERNAME, ChessComSubstitute, archive_game
from fastapi.testclient import TestClient
from repertoire_fakes import CARO_KANN, SETTINGS, Engine, Lichess, board_after
from repertoire_samples import repertoire, variant
from served_app import wait_for

from chess_analysis.catalog.descriptions import (
    DescriptionContent,
    DescriptionStore,
    MarkedPiece,
)
from chess_analysis.config import load_config
from chess_analysis.game_analysis.analysis_queue import AnalysisQueue
from chess_analysis.game_collection.analyses import GameAnalysis
from chess_analysis.game_collection.games import select_games
from chess_analysis.game_collection.storage import GameStore
from chess_analysis.move_classification import CATEGORIES_VERSION
from chess_analysis.repertoire.storage import RepertoireStore
from chess_analysis.web.app import create_app

OWN_ADDRESS = "http://127.0.0.1:8765"
CATALOG = "/api/catalog/caro-kann"
# The catalog position of `advance`: after Black's third move, 1. e4 c6 2. d4 d5 3. e5 Bf5.
ADVANCE_TARGET = "e4 c6 d4 d5 e5 Bf5"


@pytest.fixture
def data_dir(config_data) -> Path:
    # Main lines of a few moves: the catalog position follows the user's third.
    config_data["repertoire"] |= {"min_move": 1, "target_move": 4}
    config_data["catalog"]["position_move"] = 3
    return Path(config_data["data_dir"])


@pytest.fixture
def start(config_data, write_config, monkeypatch):
    """A running application on the data directory of the test."""
    clients: list[TestClient] = []
    monkeypatch.setenv("LICHESS_TOKEN", "not-a-real-token")

    def run(
        lichess: Lichess | None = None, chess_com: ChessComSubstitute | None = None
    ) -> TestClient:
        app = create_app(
            load_config(write_config(config_data)),
            explorer_transport=None if lichess is None else httpx.MockTransport(lichess),
            chess_com_transport=None if chess_com is None else httpx.MockTransport(chess_com),
        )
        client = TestClient(app, base_url=OWN_ADDRESS)
        client.__enter__()
        clients.append(client)
        return client

    def stop() -> None:
        while clients:
            clients.pop().__exit__(None, None, None)

    run.stop = stop
    yield run
    stop()


@pytest.fixture
def built(data_dir) -> None:
    """A stored Caro-Kann repertoire with the variants `advance` and `exchange`."""
    RepertoireStore(data_dir).save(
        repertoire(
            variant("advance", "d4 d5 e5 Bf5 Nf3 e6", opening=CARO_KANN, share=0.75),
            variant(
                "exchange", "d4 d5 exd5 cxd5", opening=CARO_KANN, share=0, from_own_games=True
            ),
            opening=CARO_KANN,
        )
    )


@pytest.fixture
def collect(data_dir, config_data):
    """Add games of the user to the collection, each under an opening and a variant key."""
    store = GameStore(data_dir)
    numbers = iter(range(1, 100))

    def add(
        key: str | None,
        *results: str,
        opening_id: str | None = "caro-kann",
        color: str = "black",
        pgn: str = "1. e4 c6 *",
        split_move: int | None = None,
    ) -> None:
        """`split_move` gave the key; None stands for the configured one."""
        entries = [
            archive_game(
                next(numbers),
                ended=datetime(2025, 3, 1, 12, tzinfo=UTC),
                color=color,
                result=result,
            )
            for result in results
        ]
        # A game with a key has been analysed. The running application then leaves its
        # file alone, which this store, apart from the application's, may write to.
        analysis = None
        if key is not None:
            analysis = GameAnalysis(state="ready", depth=16, categories_version=CATEGORIES_VERSION)
        if split_move is None:
            split_move = config_data["repertoire"]["split_move"]
        facts = {
            "opening_id": opening_id,
            "variant_key": key,
            "variant_split_move": None if key is None else split_move,
            "pgn": pgn,
            "analysis": analysis,
        }
        store.add(
            game.model_copy(update=facts) for game in select_games(entries, USERNAME).games
        )

    return add


def shown(client: TestClient, path: str = CATALOG) -> dict:
    response = client.get(path)
    assert response.status_code == 200, response.text
    return response.json()


def cards(client: TestClient, path: str = CATALOG) -> dict[str, dict]:
    return {card["name"]: card for card in shown(client, path)["variants"]}


def balance(wins: int = 0, draws: int = 0, losses: int = 0) -> dict:
    return {"wins": wins, "draws": draws, "losses": losses}


def test_each_variant_has_a_card_with_its_catalog_position(built, start):
    catalog = shown(start())

    assert set(catalog) == {"opening_id", "name", "color", "variants", "rebuild_suggestions"}
    assert (catalog["opening_id"], catalog["name"], catalog["color"]) == (
        "caro-kann",
        "Obrona Caro-Kann",
        "black",
    )
    assert catalog["rebuild_suggestions"] == []
    first, second = catalog["variants"]
    assert set(first) == {
        "id",
        "name",
        "share",
        "from_own_games",
        "games",
        "record",
        "moves",
        "fen",
        "description",
    }
    assert (first["id"], first["name"], first["share"]) == ("advance", "advance", 0.75)
    assert (first["from_own_games"], second["from_own_games"]) == (False, True)
    assert (first["games"], first["record"], first["description"]) == (0, balance(), None)
    # From the initial position up to the catalog position, not to the end of the line.
    assert " ".join(move["san"] for move in first["moves"]) == ADVANCE_TARGET
    assert first["fen"] == first["moves"][-1]["fen"]
    assert first["fen"] == board_after(ADVANCE_TARGET).fen()
    assert second["fen"] == board_after("e4 c6 d4 d5 exd5 cxd5").fen()


def test_the_games_of_a_variant_are_counted_from_the_user_s_side(built, collect, start):
    # The user is Black: a win is a game that Black won.
    collect("advance", "win", "win", "win", "loss", "draw", "draw")
    collect("exchange", "loss")
    # None of these belongs to a variant of this repertoire.
    collect(None, "win")
    collect("another key", "win")
    collect("advance", "loss", opening_id="english", color="white")
    collect("advance", "loss", opening_id=None)

    found = cards(start())

    assert (found["advance"]["games"], found["advance"]["record"]) == (6, balance(3, 2, 1))
    assert (found["exchange"]["games"], found["exchange"]["record"]) == (1, balance(losses=1))


def test_a_frequent_key_without_a_variant_suggests_a_rebuild(built, collect, start):
    collect("Caro-Kann Defense: Two Knights", "win", "loss", "draw")
    collect("Caro-Kann Defense: Panov", "win", "loss", "draw", "draw")
    collect("Caro-Kann Defense: Fantasy", "win", "loss", "draw")
    collect("Caro-Kann Defense: Rare", "win", "loss")
    # A variant of the repertoire needs no rebuild, however many games it has.
    collect("advance", "win", "win", "win")
    # Not counted for this opening.
    collect("Caro-Kann Defense: Rare", "win", opening_id="english", color="white")

    catalog = shown(start())

    assert catalog["rebuild_suggestions"] == [
        {"name": "Caro-Kann Defense: Panov", "games": 4},
        {"name": "Caro-Kann Defense: Fantasy", "games": 3},
        {"name": "Caro-Kann Defense: Two Knights", "games": 3},
    ]


def test_the_threshold_of_the_suggestions_is_configured(built, collect, config_data, start):
    config_data["catalog"]["min_own_games"] = 2
    collect("Caro-Kann Defense: Rare", "win", "loss")

    catalog = shown(start())

    assert catalog["rebuild_suggestions"] == [{"name": "Caro-Kann Defense: Rare", "games": 2}]


def description(opening_id: str = "caro-kann") -> DescriptionContent:
    bishop = MarkedPiece(square="f5", kind="strong", note="Przed łańcuchem.")
    return DescriptionContent(motifs=("Łańcuch c6-d5.",), pieces=(bishop,))


@pytest.mark.parametrize(
    ("described_line", "outdated"),
    [(ADVANCE_TARGET, False), ("e4 c6 d4 d5 Nc3 Bf5", True)],
    ids=["the catalog position", "an earlier catalog position"],
)
def test_a_card_shows_the_saved_description(built, data_dir, start, described_line, outdated):
    DescriptionStore(data_dir).record_generated(
        "caro-kann", "advance", board_after(described_line), description(), replacing=None
    )

    found = cards(start())

    shown_description = found["advance"]["description"]
    assert shown_description["motifs"] == ["Łańcuch c6-d5."]
    assert [piece["square"] for piece in shown_description["pieces"]] == ["f5"]
    assert (shown_description["state"], shown_description["outdated"]) == ("generated", outdated)
    assert found["exchange"]["description"] is None


def test_an_unreadable_description_file_is_reported(built, data_dir, start):
    client = start()
    path = data_dir / "catalog" / "caro-kann.json"
    path.parent.mkdir(parents=True)
    path.write_text("{", encoding="utf-8")

    response = client.get(CATALOG)

    assert response.status_code == 500
    assert "caro-kann.json" in response.json()["detail"]


@pytest.mark.parametrize(
    ("path", "reason"),
    [("/api/catalog/french", "french"), ("/api/catalog/english", "zbudowany")],
)
def test_an_unknown_or_unbuilt_opening_has_no_catalog(built, start, path, reason):
    response = start().get(path)

    assert response.status_code == 404
    assert reason in response.json()["detail"]


# A game as chess.com records it, with clocks.
OWN_GAME = (
    '[Event "Live Chess"]\n[Result "1-0"]\n\n'
    "1. c4 {[%clk 0:02:59]} 1... b6 {[%clk 0:02:58]} "
    "2. Nc3 {[%clk 0:02:55]} 2... Bb7 {[%clk 0:02:50]} 1-0\n"
)
OWN_KEY = "English Opening 1...b6"


def rebuild(client: TestClient) -> None:
    response = client.post("/api/openings/english/build", json={"refresh": False})
    assert response.status_code == 202, response.text
    url = "/api/openings/english"
    wait_for(lambda: _build_status(client, url) != "running")
    assert _build_status(client, url) == "done"


def _build_status(client: TestClient, url: str) -> str:
    openings = client.get("/api/openings").json()["openings"]
    return next(entry for entry in openings if entry["id"] == "english")["build"]["status"]


@pytest.fixture
def lichess(config_data, data_dir, monkeypatch) -> Lichess:
    """The services of a build of the English repertoire, with a few plies to a line.

    Its settings replace the longer lines that `data_dir` asks for.
    """
    config_data["explorer"]["request_interval_seconds"] = 0.001
    config_data["repertoire"] = dict(SETTINGS)
    config_data["catalog"]["position_move"] = SETTINGS["target_move"]
    engine = Engine()
    engine.rate("c4 b6", Nc3=50)
    monkeypatch.setattr("chess_analysis.web.app.Engine", lambda settings, data_dir: engine)
    answers = Lichess()
    # Five first replies, so that as many variants are selected from the explorer.
    answers.explorer.add("c4", e5=500, c5=400, Nf6=300, e6=200, g6=100)
    return answers


def test_a_rebuild_adds_the_variant_of_three_games_in_a_new_key(lichess, collect, start):
    def own_games(count: int) -> None:
        collect(
            OWN_KEY, *["win"] * count, opening_id="english", color="white", pgn=OWN_GAME
        )

    own_games(2)
    client = start(lichess)
    rebuild(client)
    before = shown(client, "/api/catalog/english")

    own_games(1)
    suggested = shown(client, "/api/catalog/english")
    rebuild(client)
    after = shown(client, "/api/catalog/english")

    assert len(before["variants"]) == 5
    assert before["rebuild_suggestions"] == []
    assert suggested["variants"] == before["variants"]
    assert suggested["rebuild_suggestions"] == [{"name": OWN_KEY, "games": 3}]
    assert after["rebuild_suggestions"] == []
    assert [card["from_own_games"] for card in after["variants"]] == [False] * 5 + [True]
    assert after["variants"][:5] == before["variants"]
    added = after["variants"][5]
    assert (added["name"], added["share"]) == (OWN_KEY, 0)
    assert (added["games"], added["record"]) == (3, balance(wins=3))
    # The catalog position follows White's second move.
    assert [move["san"] for move in added["moves"]] == ["c4", "b6", "Nc3"]

    repertoire_view = client.get("/api/openings/english").json()
    assert repertoire_view["requested_variants"] == 5
    # The opponent's replies come from the games.
    main_line = repertoire_view["variants"][5]["moves"]
    assert [move["san"] for move in main_line] == ["b6", "Nc3", "Bb7"]
    assert [entry["from_own_games"] for entry in repertoire_view["variants"]] == (
        [False] * 5 + [True]
    )
    # The added variant is practised and exported like the others.
    session = client.post(
        "/api/practice/sessions", json={"opening_id": "english", "variant_id": added["id"]}
    ).json()
    assert [move["san"] for move in session["moves"]] == ["c4", "b6"]
    assert OWN_KEY in client.get("/api/openings/english/pgn").text

    rebuild(client)
    assert client.get("/api/openings/english").json() == repertoire_view


def test_the_keys_that_the_analysis_finds_reach_the_catalog_and_the_next_build(lichess, start):
    chess_com = ChessComSubstitute()
    along_a_variant = "1. c4 e5 2. Nc3 *"
    chess_com.months["2025-03"] = [
        archive_game(number, ended=datetime(2025, 3, number, 12, tzinfo=UTC), result=result)
        | {"pgn": pgn}
        for number, (result, pgn) in enumerate(
            [("win", OWN_GAME), ("loss", OWN_GAME), ("draw", OWN_GAME), ("loss", along_a_variant)],
            start=1,
        )
    ]
    client = start(lichess, chess_com)
    rebuild(client)

    client.post("/api/games/months", json={"year": 2025, "month": 3}).raise_for_status()
    wait_for(
        lambda: all(
            game["analysis_state"] == "ready" for game in client.get("/api/games").json()["games"]
        )
    )
    suggested = shown(client, "/api/catalog/english")
    rebuild(client)
    after = cards(client, "/api/catalog/english")

    assert suggested["rebuild_suggestions"] == [{"name": OWN_KEY, "games": 3}]
    added = after[OWN_KEY]
    assert added["from_own_games"] is True
    assert (added["games"], added["record"]) == (3, balance(1, 1, 1))
    explored = after["English Opening: King's English Variation"]
    assert explored["from_own_games"] is False
    assert (explored["games"], explored["record"]) == (1, balance(losses=1))


@pytest.fixture
def outdated_keys_kept(monkeypatch) -> None:
    """The time after a start and before the application removes the keys that another
    split move gave: its background work does not run."""
    monkeypatch.setattr(AnalysisQueue, "start", lambda self: None)


def test_the_catalog_does_not_count_a_key_of_another_split_move(
    built, config_data, collect, outdated_keys_kept, start
):
    other = config_data["repertoire"]["split_move"] + 1
    collect("advance", "win")
    collect("advance", "loss", split_move=other)
    collect("Caro-Kann Defense: Panov", "win", "loss", "draw", split_move=other)

    client = start()

    advance = cards(client)["advance"]
    assert (advance["games"], advance["record"]) == (1, balance(wins=1))
    assert shown(client)["rebuild_suggestions"] == []


def test_a_build_does_not_count_a_key_of_another_split_move(
    lichess, config_data, collect, outdated_keys_kept, start
):
    other = config_data["repertoire"]["split_move"] + 1
    english = {"opening_id": "english", "color": "white", "pgn": OWN_GAME}
    # Three games under the key, as many as add a variant, but one of them is outdated.
    collect(OWN_KEY, "win", "win", **english)
    collect(OWN_KEY, "win", split_move=other, **english)
    client = start(lichess)

    rebuild(client)

    catalog = shown(client, "/api/catalog/english")
    assert [card["from_own_games"] for card in catalog["variants"]] == [False] * 5
    assert catalog["rebuild_suggestions"] == []


def test_after_a_change_of_the_split_move_the_catalog_and_a_build_use_the_new_names(
    lichess, config_data, start
):
    # Named by the position after White's second move, which a split at move 1 stops short of.
    new_key = "English Opening: English Defense"
    lichess.explorer.name("c4 b6 Nc3", new_key)
    lichess.explorer.add("c4 b6", Nc3=1000)
    chess_com = ChessComSubstitute()
    chess_com.months["2025-03"] = [
        archive_game(number, ended=datetime(2025, 3, number, 12, tzinfo=UTC), result="win")
        | {"pgn": OWN_GAME}
        for number in (1, 2, 3)
    ]
    config_data["repertoire"]["split_move"] = 1
    client = start(lichess, chess_com)
    rebuild(client)
    client.post("/api/games/months", json={"year": 2025, "month": 3}).raise_for_status()
    wait_for(
        lambda: all(
            game["analysis_state"] == "ready" for game in client.get("/api/games").json()["games"]
        )
    )
    rebuild(client)
    assert cards(client, "/api/catalog/english")[OWN_KEY]["games"] == 3
    start.stop()

    config_data["repertoire"]["split_move"] = 2
    client = start(lichess, chess_com)
    wait_for(
        lambda: shown(client, "/api/catalog/english")["rebuild_suggestions"]
        == [{"name": new_key, "games": 3}]
    )
    before = cards(client, "/api/catalog/english")
    rebuild(client)
    after = shown(client, "/api/catalog/english")

    # The variant built before the change has no games under its name any more.
    assert before[OWN_KEY]["games"] == 0
    names = [card["name"] for card in after["variants"]]
    assert OWN_KEY not in names
    added = next(card for card in after["variants"] if card["name"] == new_key)
    assert added["from_own_games"] is True
    assert (added["games"], added["record"]) == (3, balance(wins=3))
    assert after["rebuild_suggestions"] == []

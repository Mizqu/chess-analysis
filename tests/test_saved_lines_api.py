"""Saved lines: the routes, their contexts and order (games specification 4.6, 6.1)."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import chess
import pytest
from fastapi.testclient import TestClient
from repertoire_fakes import CARO_KANN, ENGLISH, board_after
from repertoire_samples import repertoire, variant

from chess_analysis.config import load_config
from chess_analysis.repertoire.storage import DataFileError, RepertoireStore
from chess_analysis.saved_lines import GameContext, SavedLineStore, game_is_over
from chess_analysis.web.app import create_app

OWN_ADDRESS = "http://127.0.0.1:8765"
ENGLISH_CONTEXT = {"opening_id": "english"}
GAME_CONTEXT = {"game_id": "game-1"}


def uci(sans: str, after: str = "") -> list[str]:
    """The UCI of the SAN moves played after the SAN moves `after`."""
    board = board_after(after)
    return [board.push_san(san).uci() for san in sans.split()]


def new_line(path: str, moves: str, context: dict = ENGLISH_CONTEXT) -> dict:
    return {"context": context, "path": uci(path), "moves": uci(moves, after=path)}


@pytest.fixture
def start_app(config_data, write_config):
    """A client of an application started on the data directory of the test."""

    def start() -> TestClient:
        app = create_app(load_config(write_config(config_data)))
        return TestClient(app, base_url=OWN_ADDRESS)

    return start


@pytest.fixture
def client(start_app) -> TestClient:
    return start_app()


@pytest.fixture
def repertoires(tmp_path) -> RepertoireStore:
    return RepertoireStore(tmp_path / "data")


@pytest.fixture
def built_english(repertoires) -> None:
    """An English repertoire with one main line from the position after 1.c4."""
    repertoires.save(repertoire(variant("a", "e5 Nc3 Nf6 g3")))


def save(client: TestClient, request: dict) -> dict:
    response = client.post("/api/saved-lines", json=request)
    assert response.status_code == 201, response.text
    return response.json()


def listed(client: TestClient, **context: str) -> list[dict]:
    response = client.get("/api/saved-lines", params=context)
    assert response.status_code == 200, response.text
    return response.json()["lines"]


def ids(lines: list[dict]) -> list[str]:
    return [line["id"] for line in lines]


def change(client: TestClient, line: dict, **changes) -> dict:
    response = client.patch(f"/api/saved-lines/{line['id']}", json=changes)
    assert response.status_code == 200, response.text
    return response.json()


def test_a_new_line_is_saved_with_its_positions_and_a_default_name(client):
    line = save(client, new_line("c4 e5", "Nc3 Nf6 g3 d5"))

    assert line["context"] == ENGLISH_CONTEXT
    assert line["fen"] == board_after("c4 e5").fen()
    assert [(move["uci"], move["san"]) for move in line["path"]] == [
        ("c2c4", "c4"),
        ("e7e5", "e5"),
    ]
    assert [move["san"] for move in line["moves"]] == ["Nc3", "Nf6", "g3", "d5"]
    assert line["moves"][-1]["fen"] == board_after("c4 e5 Nc3 Nf6 g3 d5").fen()
    assert line["name"] == "2.Nc3 Nf6 3.g3…"
    assert (line["note"], line["starred"]) == ("", False)
    created = datetime.fromisoformat(line["created_at"])
    assert datetime.now(UTC) - created < timedelta(minutes=1)
    assert listed(client, opening_id="english") == [line]


@pytest.mark.parametrize(
    ("path", "moves", "name"),
    [
        ("", "c4", "1.c4"),
        ("c4", "e5 Nc3", "1...e5 2.Nc3"),
        ("c4", "e5 Nc3 Nf6", "1...e5 2.Nc3 Nf6"),
        ("c4", "e5 Nc3 Nf6 g3", "1...e5 2.Nc3 Nf6…"),
    ],
)
def test_the_default_name_numbers_the_first_three_half_moves(client, path, moves, name):
    assert save(client, new_line(path, moves))["name"] == name


@pytest.mark.parametrize(
    "changed",
    [
        {"path": ["c2c5"]},
        {"path": ["c2c4", "c2c3"]},
        {"path": ["c4"]},
        {"path": ["0000"]},
        {"moves": ["e7e4"]},
        {"moves": ["e7e5", "e7e5"]},
        {"moves": ["e7e5", "0000"]},
        {"moves": [""]},
        {"moves": []},
        {"context": {"opening_id": "unknown"}},
        {"context": {"opening_id": "english", "game_id": "game-1"}},
        {"context": {"game_id": ""}},
        {"context": {}},
    ],
)
def test_a_line_that_cannot_be_saved_is_refused(client, changed):
    response = client.post("/api/saved-lines", json=new_line("c4", "e5") | changed)

    assert response.status_code == 422
    assert listed(client, opening_id="english") == []


def test_castling_is_kept_in_its_usual_spelling(client):
    request = new_line("e4 e5 Nf3 Nc6 Bc4 Bc5", "O-O")
    # The king moving onto its rook, which also names castling.
    request["moves"] = ["e1h1"]

    assert [move["uci"] for move in save(client, request)["moves"]] == ["e1g1"]


@pytest.mark.parametrize(
    ("path", "moves"),
    [
        pytest.param("f3 e5 g4", "Qh4#", id="mate"),
        pytest.param(
            "e3 a5 Qh5 Ra6 Qxa5 h5 h4 Rah6 Qxc7 f6 Qxd7+ Kf7 Qxb7 Qd3 Qxb8 Qh7 Qxc8 Kg6",
            "Qe6",
            id="stalemate",
        ),
        pytest.param(
            "Nf3 Nf6 Ng1 Ng8 Nf3 Nf6 Ng1",
            "Ng8",
            id="third occurrence of a position, counted from the initial one",
        ),
    ],
)
def test_a_line_says_that_its_last_move_ends_the_game(client, path, moves):
    line = save(client, new_line(path, moves))

    assert line["game_over"] is True
    assert listed(client, opening_id="english") == [line]


@pytest.mark.parametrize(
    ("path", "moves"),
    [
        pytest.param("c4", "e5", id="the opening"),
        pytest.param("e4 f5 exf5 g6", "Qh5", id="a threat"),
        pytest.param("e4 f5", "Qh5+", id="check with a defence"),
        pytest.param("Nf3 Nf6 Ng1", "Ng8", id="second occurrence of a position"),
    ],
)
def test_a_line_that_can_be_continued_does_not_end_the_game(client, path, moves):
    assert save(client, new_line(path, moves))["game_over"] is False


@pytest.mark.parametrize(("clock", "over"), [(98, False), (99, True)])
def test_fifty_moves_without_capture_or_pawn_move_end_the_game(clock, over):
    board = chess.Board(f"4k3/8/8/8/8/8/8/R3K3 w - - {clock} 80")
    board.push_san("Ra2")

    assert game_is_over(board) is over


@pytest.mark.parametrize(
    ("fen", "over"),
    [
        pytest.param("4k3/8/8/8/8/8/8/4KN2 b - - 0 1", True, id="a lone knight"),
        pytest.param("4k3/8/8/8/8/8/4P3/4K3 b - - 0 1", False, id="a pawn"),
    ],
)
def test_material_that_cannot_mate_ends_the_game(fen, over):
    assert game_is_over(chess.Board(fen)) is over


def test_a_line_that_is_shortened_no_longer_ends_the_game(client):
    line = save(client, new_line("f3 e5", "g4 Qh4#"))

    shortened = change(client, line, moves=uci("g4", after="f3 e5"))

    assert (line["game_over"], shortened["game_over"]) == (True, False)


def test_recorded_moves_replace_the_earlier_ones_so_a_line_grows_and_shrinks(client):
    line = save(client, new_line("c4", "e5"))

    grown = change(client, line, moves=uci("e5 Nc3 Nf6 g3", after="c4"))
    assert [move["san"] for move in grown["moves"]] == ["e5", "Nc3", "Nf6", "g3"]
    assert grown["name"] == "1...e5 2.Nc3 Nf6…"

    shrunk = change(client, line, moves=uci("e5 Nc3 Nf6", after="c4"))
    assert [move["san"] for move in shrunk["moves"]] == ["e5", "Nc3", "Nf6"]
    assert listed(client, opening_id="english") == [shrunk]


def test_name_note_and_star_are_changed_one_at_a_time(client):
    line = save(client, new_line("c4", "e5"))

    named = change(client, line, name="  Odwrócony Sycylijczyk  ")
    assert named == line | {"name": "Odwrócony Sycylijczyk"}
    noted = change(client, line, note="Uważać na d5.")
    assert noted == named | {"note": "Uważać na d5."}
    starred = change(client, line, starred=True)
    assert starred == noted | {"starred": True}
    longer = change(client, line, moves=uci("e5 Nc3", after="c4"))
    assert (longer["name"], longer["note"], longer["starred"]) == (
        "Odwrócony Sycylijczyk",
        "Uważać na d5.",
        True,
    )
    assert change(client, line, starred=False, note="")["note"] == ""
    # An empty name brings the default one back.
    assert change(client, line, name="")["name"] == "1...e5 2.Nc3"


@pytest.mark.parametrize(
    "changes",
    [
        {"moves": ["e7e4"]},
        {"moves": []},
        {"starred": "yes"},
        {"path": ["c2c4"]},
    ],
)
def test_a_change_that_cannot_be_made_leaves_the_line(client, changes):
    line = save(client, new_line("c4", "e5"))

    response = client.patch(f"/api/saved-lines/{line['id']}", json={"note": "x"} | changes)

    assert response.status_code == 422
    assert listed(client, opening_id="english") == [line]


def test_a_deleted_line_is_gone(client):
    kept = save(client, new_line("c4", "e5"))
    deleted = save(client, new_line("c4", "c5"))
    address = f"/api/saved-lines/{deleted['id']}"

    assert client.delete(address).status_code == 204

    assert listed(client, opening_id="english") == [kept]
    assert client.delete(address).status_code == 404
    assert client.patch(address, json={"note": "x"}).status_code == 404


@pytest.mark.parametrize(
    ("params", "status"),
    [
        ({}, 422),
        ({"opening_id": "english", "game_id": "game-1"}, 422),
        ({"opening_id": "unknown"}, 404),
        ({"game_id": ""}, 422),
    ],
)
def test_listing_needs_one_known_context(client, params, status):
    assert client.get("/api/saved-lines", params=params).status_code == status


def test_a_line_of_an_opening_belongs_to_that_opening_alone(client, repertoires, built_english):
    # Its checkpoint is also on a main line of the other opening.
    repertoires.save(repertoire(variant("b", "d4 d5", opening=CARO_KANN), opening=CARO_KANN))
    line = save(client, new_line("e4 c6 d4", "d5", ENGLISH_CONTEXT))

    assert listed(client, opening_id="english") == [line]
    assert listed(client, opening_id="caro-kann") == []
    assert listed(client, game_id="game-1") == []


def test_a_line_of_a_game_belongs_to_that_game_alone(client):
    line = save(client, new_line("d4", "d5", GAME_CONTEXT))

    assert listed(client, game_id="game-1") == [line]
    assert listed(client, game_id="game-2") == []


@pytest.mark.parametrize(
    ("path", "move"),
    [
        pytest.param("c4", "c5", id="the starting position of the opening"),
        pytest.param("c4 e5 Nc3", "Nc6", id="inside a main line"),
        pytest.param("c4 e5 Nc3 Nf6 g3", "d5", id="the target position"),
        pytest.param("g3 e5 c4 Nf6 Nc3", "d5", id="another move order"),
    ],
)
def test_a_game_line_from_a_main_line_position_shows_in_the_opening(
    client, built_english, path, move
):
    line = save(client, new_line(path, move, GAME_CONTEXT))

    assert listed(client, opening_id="english") == [line]
    assert listed(client, game_id="game-1") == [line]
    assert listed(client, opening_id="caro-kann") == []


@pytest.mark.parametrize(
    "path",
    [
        pytest.param("d4 d5", id="a game outside the repertoire"),
        pytest.param("", id="before the starting position of the opening"),
        pytest.param("c4 e5 Nc3 Nc6", id="off the main line"),
    ],
)
def test_a_game_line_from_another_position_shows_in_the_game_alone(
    client, built_english, path
):
    line = save(client, new_line(path, "a3", GAME_CONTEXT))

    assert listed(client, game_id="game-1") == [line]
    assert listed(client, opening_id="english") == []


def test_the_checkpoint_decides_and_not_the_moves_that_follow(client, built_english):
    # The first move of the line leads into the repertoire.
    save(client, new_line("", "c4", GAME_CONTEXT))

    assert listed(client, opening_id="english") == []


@pytest.mark.parametrize("built", [True, False])
def test_a_game_line_from_a_position_with_a_saved_choice_shows_in_the_opening(
    client, repertoires, built
):
    if built:
        repertoires.save(repertoire(variant("a", "e5 Nc3")))
    position = board_after("c4 c5")
    repertoires.set_choice(ENGLISH.id, position, position.parse_san("g3"))
    line = save(client, new_line("c4 c5", "Nf3", GAME_CONTEXT))

    assert listed(client, opening_id="english") == [line]


def test_a_rebuild_changes_which_game_lines_the_opening_shows(client, repertoires):
    line = save(client, new_line("c4 e5", "Nc3", GAME_CONTEXT))
    assert listed(client, opening_id="english") == []

    repertoires.save(repertoire(variant("a", "e5 Nc3")))

    assert listed(client, opening_id="english") == [line]


def test_starred_lines_come_first_and_then_the_newest(client, built_english):
    first, second, third = (
        save(client, new_line("c4", moves)) for moves in ("e5", "c5", "Nf6")
    )
    game = save(client, new_line("c4 e5", "g3", GAME_CONTEXT))

    assert ids(listed(client, opening_id="english")) == ids([game, third, second, first])

    change(client, first, starred=True)
    change(client, third, starred=True)

    assert ids(listed(client, opening_id="english")) == ids([third, first, game, second])


def test_the_order_follows_the_dates_of_the_lines(tmp_path):
    start = datetime(2026, 3, 14, 12, tzinfo=UTC)
    # The clock of the computer went back between the second and the third line.
    dates = iter([start, start + timedelta(hours=2), start + timedelta(hours=1)])
    store = SavedLineStore(tmp_path, now=lambda: next(dates))
    context = GameContext(game_id="game-1")
    first, second, third = (
        store.create(context, [], [move]) for move in ("e2e4", "d2d4", "c2c4")
    )

    assert store.of_game("game-1") == [second, third, first]


def test_of_two_lines_of_one_instant_the_later_comes_first(tmp_path):
    store = SavedLineStore(tmp_path, now=lambda: datetime(2026, 3, 14, tzinfo=UTC))
    context = GameContext(game_id="game-1")
    first, second = (store.create(context, [], [move]) for move in ("e2e4", "d2d4"))

    assert store.of_game("game-1") == [second, first]


def test_saved_lines_are_there_after_a_restart(start_app):
    before = start_app()
    line = save(before, new_line("c4", "e5"))
    line = change(before, line, moves=uci("e5 Nc3", after="c4"), name="Plan", starred=True)

    assert listed(start_app(), opening_id="english") == [line]


def test_changes_made_at_the_same_time_are_all_kept(tmp_path):
    store = SavedLineStore(tmp_path, now=lambda: datetime.now(UTC))
    context = GameContext(game_id="game-1")
    with ThreadPoolExecutor(max_workers=8) as threads:
        lines = list(threads.map(lambda _: store.create(context, [], ["e2e4"]), range(16)))
        submitted = [
            threads.submit(store.change, line.id, **changes)
            for line in lines
            for changes in ({"moves": ["e2e4", "e7e5"]}, {"note": "n"}, {"starred": True})
        ]
        for task in submitted:
            task.result()

    kept = SavedLineStore(tmp_path, now=lambda: datetime.now(UTC)).of_game("game-1")
    assert sorted(line.id for line in kept) == sorted(line.id for line in lines)
    assert {(line.moves, line.note, line.starred) for line in kept} == {
        (("e2e4", "e7e5"), "n", True)
    }


@pytest.mark.parametrize(
    "content",
    [
        pytest.param("not JSON", id="no JSON"),
        pytest.param('{"schema_version": 1, "lines": [{}]}', id="a broken line"),
        pytest.param(
            '{"schema_version": 1, "lines": [{"id": "a", "context": {"game_id": "g"},'
            ' "path": [], "moves": ["e2e5"], "name": null, "note": "", "starred": false,'
            ' "created_at": "2026-03-14T12:00:00Z"}]}',
            id="an illegal move",
        ),
    ],
)
def test_a_file_that_cannot_be_used_is_reported_and_left_alone(client, tmp_path, content):
    path = tmp_path / "data" / "saved-lines.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")

    for response in (
        client.get("/api/saved-lines", params={"game_id": "g"}),
        client.post("/api/saved-lines", json=new_line("c4", "e5")),
    ):
        assert response.status_code == 500
        assert "saved-lines.json" in response.json()["detail"]
    assert path.read_text(encoding="utf-8") == content


def test_the_application_does_not_start_on_an_unknown_schema_version(start_app, tmp_path):
    path = tmp_path / "data" / "saved-lines.json"
    path.parent.mkdir(parents=True)
    path.write_text('{"schema_version": 2, "lines": []}', encoding="utf-8")

    with pytest.raises(DataFileError, match="saved-lines.json"):
        start_app()

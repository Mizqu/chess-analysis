"""Which games of an archive are collected, and how they are stored."""

import json
import logging
import threading
from datetime import UTC, datetime
from pathlib import Path

import pytest
from chess_com_substitute import USERNAME, archive_game

from chess_analysis.game_collection import storage as storage_module
from chess_analysis.game_collection.analyses import AnalysedMove, GameAnalysis
from chess_analysis.game_collection.games import Game, select_games
from chess_analysis.game_collection.storage import GameStore, LastCheck, SyncState
from chess_analysis.move_classification import Category
from chess_analysis.repertoire.storage import DataFileError

FIXTURE = Path(__file__).parent / "fixtures" / "chess_com" / "month_archive.json"


def numbered(games) -> list[int]:
    """The numbers that `archive_game` built the games from."""
    return [int(game.uuid.rsplit("-", 1)[1]) for game in games]


def collected(*entries) -> list:
    return list(select_games(entries, USERNAME).games)


@pytest.fixture
def real_games() -> list[dict]:
    """Games captured from chess.com, with anonymised opponents."""
    return json.loads(FIXTURE.read_text(encoding="utf-8"))["body"]["games"]


def test_the_games_of_a_real_archive_are_collected(real_games):
    selected = select_games(real_games, USERNAME)

    assert selected.unreadable == 0
    # Read off the captured archive: who played which colour and how the game ended.
    assert [(game.color, game.result) for game in selected.games] == [
        ("black", "loss"),
        ("white", "win"),
        ("black", "win"),
        ("white", "loss"),
        ("black", "draw"),
    ]
    first = selected.games[0]
    assert first.uuid == "00000000-0000-4000-8000-000000000001"
    assert first.url == "https://www.chess.com/game/live/1"
    assert first.end_time == 1792325271
    assert (first.time_class, first.time_control, first.rated) == ("rapid", "600", True)
    assert first.white.model_dump() == {"username": "opponent-1", "rating": 1056, "result": "win"}
    assert first.black.model_dump() == {
        "username": "Test-Player",
        "rating": 1034,
        "result": "resigned",
    }
    assert first.pgn == real_games[0]["pgn"]
    assert first.opening_id is None


def test_the_user_is_recognised_whatever_the_capital_letters(real_games):
    assert len(select_games(real_games, "TEST-PLAYER").games) == 5


@pytest.mark.parametrize(
    ("own", "other", "result"),
    [
        ("win", "checkmated", "win"),
        ("checkmated", "win", "loss"),
        ("timeout", "win", "loss"),
        ("abandoned", "win", "loss"),
        ("agreed", "agreed", "draw"),
        ("repetition", "repetition", "draw"),
        ("timevsinsufficient", "timevsinsufficient", "draw"),
        ("50move", "50move", "draw"),
    ],
)
def test_the_result_is_the_user_s(own, other, result):
    entry = archive_game(1)
    entry["white"]["result"] = own
    entry["black"]["result"] = other

    assert [game.result for game in collected(entry)] == [result]


@pytest.mark.parametrize("rules", ["chess960", "bughouse", "kingofthehill", "crazyhouse"])
def test_variants_are_left_out_without_a_problem(rules):
    selected = select_games([archive_game(1, rules=rules), archive_game(2)], USERNAME)

    assert numbered(selected.games) == [2]
    assert selected.unreadable == 0


def test_a_variant_need_not_have_the_shape_of_a_standard_game():
    selected = select_games([{"rules": "bughouse"}], USERNAME)

    assert (selected.games, selected.unreadable) == ((), 0)


def test_a_game_from_another_starting_position_is_left_out_without_a_problem():
    entry = archive_game(1)
    entry["initial_setup"] = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKB1R w KQkq - 0 1"

    selected = select_games([entry, archive_game(2)], USERNAME)

    assert numbered(selected.games) == [2]
    assert selected.unreadable == 0


def test_a_game_without_a_starting_position_starts_from_the_usual_one():
    entry = archive_game(1)
    entry["initial_setup"] = ""

    assert numbered(collected(entry)) == [1]


@pytest.mark.parametrize("moves", ["0-1", "1. e4 0-1"])
def test_a_game_broken_off_after_at_most_one_move_is_collected(moves):
    entry = archive_game(1)
    entry["pgn"] = f'[Event "Live Chess"]\n\n{moves}\n'

    assert numbered(collected(entry)) == [1]


def _without(key):
    def change(entry):
        del entry[key]

    return change


def _with(value, *keys):
    def change(entry):
        for key in keys[:-1]:
            entry = entry[key]
        entry[keys[-1]] = value

    return change


@pytest.mark.parametrize(
    "change",
    [
        _without("uuid"),
        _without("rules"),
        _without("pgn"),
        _without("white"),
        _with("", "uuid"),
        _with("1792325271", "end_time"),
        _with(-1, "end_time"),
        _with("1000", "white", "rating"),
        _with(None, "black", "result"),
        _with("stranger", "white", "username"),
        _with("not a position of Test-Player", "initial_setup"),
    ],
    ids=[
        "no uuid",
        "no rules",
        "no pgn",
        "no white",
        "empty uuid",
        "end time as text",
        "negative end time",
        "rating as text",
        "no result",
        "the user did not play",
        "unreadable starting position",
    ],
)
def test_a_game_of_an_unexpected_shape_is_left_out_and_logged_without_names(change, caplog):
    broken = archive_game(1)
    change(broken)

    with caplog.at_level(logging.WARNING):
        selected = select_games([broken, archive_game(2)], USERNAME)

    assert numbered(selected.games) == [2]
    assert selected.unreadable == 1
    [entry] = caplog.records
    for name in ("Test-Player", "opponent-1", "stranger"):
        assert name not in entry.getMessage()


@pytest.mark.parametrize("entry", [None, "a game", []])
def test_an_entry_that_is_no_object_is_left_out(entry):
    selected = select_games([entry], USERNAME)

    assert (selected.games, selected.unreadable) == ((), 1)


@pytest.fixture
def store(tmp_path) -> GameStore:
    return GameStore(tmp_path)


def test_a_game_is_found_by_its_url_in_any_month(store):
    store.add(
        collected(
            archive_game(1, ended=datetime(2026, 10, 3, tzinfo=UTC)),
            archive_game(2, ended=datetime(2026, 11, 3, tzinfo=UTC)),
        )
    )

    assert store.game_at("https://www.chess.com/game/live/1").uuid == archive_game(1)["uuid"]
    assert store.game_at("https://www.chess.com/game/live/2").uuid == archive_game(2)["uuid"]


@pytest.mark.parametrize(
    "url",
    [
        "https://www.chess.com/game/live/3",
        "https://www.chess.com/game/live/1/",
        "https://www.chess.com/game/daily/1",
        "http://www.chess.com/game/live/1",
        "",
    ],
)
def test_no_game_is_found_by_another_address(store, url):
    store.add(collected(archive_game(1)))

    assert store.game_at(url) is None


def test_games_are_stored_by_the_month_in_utc_in_which_they_ended(store, tmp_path):
    last_of_october = archive_game(1, ended=datetime(2026, 10, 31, 23, 59, 59, tzinfo=UTC))
    first_of_november = archive_game(2, ended=datetime(2026, 11, 1, 0, 0, 0, tzinfo=UTC))

    store.add(collected(first_of_november, last_of_october))

    for month, number in (("2026-10", 1), ("2026-11", 2)):
        stored = json.loads((tmp_path / "games" / f"{month}.json").read_text(encoding="utf-8"))
        assert stored["schema_version"] == 2
        assert [game["uuid"] for game in stored["games"]] == [archive_game(number)["uuid"]]


def test_games_survive_a_restart_newest_first(tmp_path):
    games = collected(
        archive_game(1, ended=datetime(2026, 11, 3, tzinfo=UTC)),
        archive_game(2, ended=datetime(2026, 9, 1, tzinfo=UTC)),
        archive_game(3, ended=datetime(2026, 11, 20, tzinfo=UTC)),
    )
    GameStore(tmp_path).add(games)

    restarted = GameStore(tmp_path)

    assert numbered(restarted.games()) == [3, 1, 2]
    assert restarted.game(games[1].uuid) == games[1]
    assert restarted.game("unknown") is None


def test_a_stored_game_is_not_repeated_and_what_was_found_out_about_it_is_not_replaced(store):
    original = collected(archive_game(1))
    assert numbered(store.add(original).added) == [1]
    changed = original[0].model_copy(update={"opening_id": "english"})
    store.add([changed])

    stored = store.add([original[0], *collected(archive_game(2), archive_game(2))])

    assert numbered(stored.added) == [2]
    assert stored.replaced == []
    assert sorted(numbered(store.games())) == [1, 2]
    assert store.game(original[0].uuid).opening_id is None


def test_a_file_that_cannot_be_read_is_never_written_over(store, tmp_path, caplog):
    broken = tmp_path / "games" / "2026-11.json"
    broken.parent.mkdir()
    broken.write_text('{"schema_version": 1, "games": [{"uuid": "x"', encoding="utf-8")
    other = collected(archive_game(1, ended=datetime(2026, 10, 5, tzinfo=UTC)))
    store.add(other)

    with pytest.raises(DataFileError, match="2026-11.json"):
        store.add(collected(archive_game(2)))

    assert broken.read_text(encoding="utf-8").endswith('{"uuid": "x"')
    assert store.games() == other


def month_file(tmp_path: Path, version: int, **analysis) -> Path:
    """A month file of one analysed game, written as that version of the file holds it."""
    [game] = collected(archive_game(1))
    stored = game.model_dump(mode="json")
    stored["analysis"] = {
        "state": "ready",
        "depth": 16,
        "moves": [
            {"uci": "e2e4", "category": "good", "loss": 0.01, "clock": None},
        ],
        "positions": [],
        "book_unknown": False,
        "problem": None,
    } | analysis
    path = tmp_path / "games" / "2026-11.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(
        json.dumps({"schema_version": version, "games": [stored]}), encoding="utf-8"
    )
    return path


def test_a_file_of_the_first_version_is_read_and_written_in_the_second(tmp_path):
    path = month_file(tmp_path, 1)
    content = path.read_bytes()

    store = GameStore(tmp_path)
    [game] = store.games()

    assert [move.category for move in game.analysis.moves] == ["good"]
    # An analysis that says nothing about the rules was made by the first ones.
    assert game.analysis.categories_version == 1
    assert path.read_bytes() == content

    store.change_all(with_variant("A"))

    written = json.loads(path.read_text(encoding="utf-8"))
    assert written["schema_version"] == 2
    [kept] = written["games"]
    assert kept["variant_key"] == "A"
    assert kept["analysis"]["categories_version"] == 1
    assert [move["category"] for move in kept["analysis"]["moves"]] == ["good"]


def test_a_game_added_to_a_file_of_the_first_version_makes_it_the_second(tmp_path):
    path = month_file(tmp_path, 1)

    GameStore(tmp_path).add(collected(archive_game(2)))

    assert json.loads(path.read_text(encoding="utf-8"))["schema_version"] == 2
    assert sorted(numbered(GameStore(tmp_path).games())) == [1, 2]


@pytest.mark.parametrize("category", ["brilliant", "great", "excellent"])
def test_a_file_of_the_second_version_holds_the_new_categories(category, tmp_path):
    month_file(
        tmp_path,
        2,
        categories_version=2,
        moves=[{"uci": "e2e4", "category": category, "loss": 0.0, "clock": None}],
    )

    [game] = GameStore(tmp_path).games()

    assert [move.category for move in game.analysis.moves] == [category]
    assert game.analysis.categories_version == 2


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("2026-11.json", '{"schema_version": 99}'),
        ("2026-11.json", '{"schema_version": 3, "games": []}'),
        ("2026-11.json", "{}"),
        ("sync.json", '{"schema_version": 99}'),
        ("sync.json", '{"schema_version": 3, "months": {}, "last": null}'),
        ("sync.json", "{}"),
    ],
)
def test_a_file_of_an_unknown_version_is_named(name, content, tmp_path):
    path = tmp_path / "games" / name
    path.parent.mkdir()
    path.write_text(content, encoding="utf-8")

    with pytest.raises(DataFileError) as caught:
        GameStore(tmp_path)

    assert str(path) in str(caught.value)


def test_absent_known_and_broken_files_do_not_stop_the_start(tmp_path):
    GameStore(tmp_path).add(
        collected(archive_game(1, ended=datetime(2026, 10, 5, tzinfo=UTC)))
    )
    (tmp_path / "games" / "2026-11.json").write_text("half a fi", encoding="utf-8")
    (tmp_path / "games" / "sync.json").write_bytes(b"\xff\xfe")

    restarted = GameStore(tmp_path)

    assert restarted.sync_state() == SyncState()
    assert numbered(restarted.games()) == [1]


def test_an_unknown_version_that_appears_while_running_leaves_the_other_months(
    store, tmp_path, caplog
):
    store.add(collected(archive_game(1, ended=datetime(2026, 10, 5, tzinfo=UTC))))
    path = tmp_path / "games" / "2026-11.json"
    path.write_text('{"schema_version": 99, "games": []}', encoding="utf-8")
    november = collected(archive_game(2, ended=datetime(2026, 11, 5, tzinfo=UTC)))

    with pytest.raises(DataFileError) as caught:
        store.add(november)
    store.change_all(with_variant("A"))

    assert str(path) in str(caught.value)
    assert [(game.variant_key, numbered([game])) for game in store.games()] == [("A", [1])]
    assert str(path) in caplog.text
    assert path.read_text(encoding="utf-8") == '{"schema_version": 99, "games": []}'

    # Once the file is mended, the month is used again without a restart.
    path.write_text('{"schema_version": 1, "games": []}', encoding="utf-8")
    assert numbered(store.add(november).added) == [2]


def _damaged_game(change):
    def damage(content: bytes) -> bytes:
        stored = json.loads(content)
        change(stored["games"][0])
        return json.dumps(stored).encode("utf-8")

    return damage


@pytest.mark.parametrize(
    ("damage", "problem"),
    [
        (
            _damaged_game(_with("opponent-1", "black")),
            "games.0.black: model_type",
        ),
        (
            _damaged_game(_with("1500 Elo", "white", "rating")),
            "games.0.white.rating: int_parsing",
        ),
        (
            lambda content: content.replace(b"opponent-1", b"opponent-\xff"),
            "to nie jest tekst UTF-8",
        ),
    ],
    ids=["player not an object", "rating not a number", "not UTF-8"],
)
def test_a_file_that_cannot_be_read_is_reported_without_its_values(
    damage, problem, store, tmp_path, caplog
):
    november = collected(archive_game(1, ended=datetime(2026, 11, 5, tzinfo=UTC)))
    store.add(
        [*november, *collected(archive_game(2, ended=datetime(2026, 10, 5, tzinfo=UTC)))]
    )
    path = tmp_path / "games" / "2026-11.json"
    damaged = damage(path.read_bytes())
    assert damaged != path.read_bytes()
    path.write_bytes(damaged)
    expected = f"Nie można odczytać pliku danych {path}: {problem}"

    for use in (
        lambda: store.add(
            collected(archive_game(3, ended=datetime(2026, 11, 6, tzinfo=UTC)))
        ),
        lambda: store.change(november[0], with_variant("A")),
    ):
        with pytest.raises(DataFileError) as caught:
            use()
        assert str(caught.value) == expected
        # Nor in a traceback: the cause would repeat the values.
        assert caught.value.__cause__ is None
        assert caught.value.__suppress_context__

    with caplog.at_level(logging.WARNING):
        listed = store.games()
        assert [entry.getMessage() for entry in caplog.records] == [expected]
        caplog.clear()
        store.change_all(with_variant("A"))
        assert [entry.getMessage() for entry in caplog.records] == [expected]

    assert numbered(listed) == [2]
    assert path.read_bytes() == damaged


def test_an_unreadable_synchronisation_state_counts_as_none_and_is_replaced(
    store, tmp_path, caplog
):
    path = tmp_path / "games" / "sync.json"
    path.parent.mkdir()
    path.write_text(
        '{"schema_version": 1, "months": {}, "last": "opponent-1"}', encoding="utf-8"
    )
    state = SyncState(
        last=LastCheck(
            checked_at=datetime(2026, 11, 5, tzinfo=UTC),
            outcome="unchanged",
            added=0,
            message=None,
        )
    )

    with caplog.at_level(logging.WARNING):
        assert store.sync_state() == SyncState()
    store.save_sync_state(state)

    assert [entry.getMessage() for entry in caplog.records] == [
        "Pominięto nieczytelny stan synchronizacji: "
        f"Nie można odczytać pliku danych {path}: last: model_type"
    ]
    assert GameStore(tmp_path).sync_state() == state


def with_variant(key: str):
    return lambda game: game.model_copy(update={"variant_key": key})


def test_a_stored_game_can_be_changed_without_touching_the_others(store):
    first, second = collected(archive_game(1), archive_game(2))
    store.add([first, second])

    changed = store.change(first, with_variant("A"))

    assert changed == store.game(first.uuid)
    assert changed.variant_key == "A"
    assert store.game(second.uuid) == second


def test_a_change_receives_the_game_as_stored_now(store):
    [original] = collected(archive_game(1))
    store.add([original])
    store.change(original, with_variant("A"))

    # The caller still holds the game as it was before that change.
    store.change(
        original, lambda game: game.model_copy(update={"opening_id": game.variant_key})
    )

    assert (store.game(original.uuid).opening_id, store.game(original.uuid).variant_key) == (
        "A",
        "A",
    )


def test_a_game_that_is_not_stored_cannot_be_changed(store, tmp_path):
    [game] = collected(archive_game(1))

    assert store.change(game, with_variant("A")) is None
    assert not (tmp_path / "games").exists()


def test_a_game_that_arrives_during_a_change_of_its_month_is_kept(store):
    first, second = collected(archive_game(1), archive_game(2))
    store.add([first])
    changing = threading.Event()
    release = threading.Event()

    def slow(game):
        changing.set()
        assert release.wait(5)
        return game.model_copy(update={"variant_key": "A"})

    change = threading.Thread(target=store.change, args=(first, slow))
    change.start()
    assert changing.wait(5)
    addition = threading.Thread(target=store.add, args=([second],))
    addition.start()
    # The addition waits for the change, which would otherwise write over it.
    addition.join(0.2)
    assert addition.is_alive()
    release.set()
    change.join(5)
    addition.join(5)

    assert sorted(numbered(store.games())) == [1, 2]
    assert store.game(first.uuid).variant_key == "A"


def test_every_game_can_be_changed_at_once(store):
    store.add(
        collected(
            archive_game(1, ended=datetime(2026, 10, 5, tzinfo=UTC)),
            archive_game(2, ended=datetime(2026, 11, 5, tzinfo=UTC)),
        )
    )

    store.change_all(with_variant("A"))

    assert [game.variant_key for game in store.games()] == ["A", "A"]


def test_a_change_of_every_game_leaves_a_file_that_cannot_be_read(store, tmp_path, caplog):
    broken = tmp_path / "games" / "2026-11.json"
    broken.parent.mkdir()
    broken.write_text("half a fi", encoding="utf-8")
    store.add(collected(archive_game(1, ended=datetime(2026, 10, 5, tzinfo=UTC))))

    store.change_all(with_variant("A"))

    assert [game.variant_key for game in store.games()] == ["A"]
    assert broken.read_text(encoding="utf-8") == "half a fi"


# What chess.com reports again about a stored game (finished game import specification 4.4).

NOVEMBER_FILE = "2026-11.json"
OCTOBER_END = datetime(2026, 10, 31, 23, 0, tzinfo=UTC)
OTHER_MOVES = "1. d4 d5 *"


def found_out(game: Game) -> Game:
    """`game` with the opening, variant and analysis that the application found out."""
    analysis = GameAnalysis(
        state="ready",
        depth=16,
        moves=(
            AnalysedMove(uci="e2e4", category=Category.GOOD, loss=0.01, clock=None),
            AnalysedMove(uci="e7e5", category=Category.BLUNDER, loss=0.4, clock=None),
        ),
    )
    return game.model_copy(
        update={
            "opening_id": "english",
            "variant_key": "Partia angielska 1...e5",
            "variant_split_move": 6,
            "analysis": analysis,
        }
    )


@pytest.fixture
def analysed(store) -> Game:
    """Game 1 of November, stored with an analysis, a variant and an opening."""
    [original] = collected(archive_game(1))
    store.add([original])
    store.change(original, found_out)
    return original


def reported(**fields) -> list[Game]:
    """Game 1 as the archive reports it again, with `fields` of its entry changed."""
    return collected(archive_game(1) | fields)


def month_path(tmp_path: Path, name: str = NOVEMBER_FILE) -> Path:
    return tmp_path / "games" / name


def test_another_ranking_replaces_the_game_and_keeps_what_was_found_out_about_it(
    store, analysed
):
    entry = archive_game(1)
    entry["white"]["rating"] = 1234

    result = store.add(collected(entry))

    assert result.added == []
    [game] = store.games()
    assert result.replaced == [game]
    assert game.white.rating == 1234
    assert (game.opening_id, game.variant_key, game.variant_split_move) == (
        "english",
        "Partia angielska 1...e5",
        6,
    )
    assert game.summary().analysis_state == "ready"


@pytest.mark.parametrize(
    "fields",
    [
        {"time_control": "999"},
        {"rated": False},
        {"time_class": "rapid"},
        {"url": "https://www.chess.com/game/live/9"},
    ],
    ids=["time control", "rated", "time class", "url"],
)
def test_a_change_of_any_other_field_replaces_the_game_too(store, analysed, fields):
    result = store.add(reported(**fields))

    assert len(result.replaced) == 1
    [game] = store.games()
    assert game.analysis.state == "ready"
    assert {name: getattr(game, name) for name in fields} == fields


def test_another_result_replaces_the_game(store, analysed):
    entry = archive_game(1)
    entry["black"]["result"] = "timeout"

    store.add(collected(entry))

    [game] = store.games()
    assert game.black.result == "timeout"
    assert game.analysis.state == "ready"


def test_the_clocks_that_the_archive_adds_to_the_record_keep_the_analysis(store, analysed):
    clocks = "1. e4 {[%clk 0:09:58.1]} e5 {[%clk 0:09:57.9]} *"

    result = store.add(reported(pgn=clocks))

    [game] = store.games()
    assert result.replaced == [game]
    assert game.pgn == clocks
    assert game.analysis.state == "ready"


def test_other_moves_remove_the_analysis_and_the_variant_and_queue_the_game(store, analysed):
    # What the preparation of the application gives a game of these moves.
    arriving = reported(pgn=OTHER_MOVES)[0].model_copy(update={"opening_id": "queens-pawn"})

    result = store.add([arriving])

    [game] = store.games()
    assert result.replaced == [game]
    assert game.pgn == OTHER_MOVES
    assert (game.opening_id, game.variant_key, game.variant_split_move) == (
        "queens-pawn",
        None,
        None,
    )
    assert game.analysis is None
    assert game.summary().analysis_state == "queued"


def test_the_same_data_leave_the_file_unwritten(store, analysed, tmp_path, monkeypatch):
    before = month_path(tmp_path).read_bytes()
    modified = month_path(tmp_path).stat().st_mtime_ns
    monkeypatch.setattr(
        "chess_analysis.game_collection.storage._save",
        lambda *_: pytest.fail("a file without a change was written"),
    )

    # What the archive brings again, with the opening that the preparation gives it.
    result = store.add([analysed.model_copy(update={"opening_id": "queens-pawn"})])

    assert (result.added, result.replaced) == ([], [])
    assert month_path(tmp_path).read_bytes() == before
    assert month_path(tmp_path).stat().st_mtime_ns == modified


def test_a_game_that_ended_in_another_month_moves_to_its_file_with_what_was_found_out(
    store, analysed, tmp_path
):
    other = archive_game(2)
    store.add(collected(other))

    result = store.add(reported(end_time=int(OCTOBER_END.timestamp())))

    assert result.added == []
    assert numbered(result.replaced) == [1]
    assert numbered(store.games()) == [2, 1]
    october = json.loads(month_path(tmp_path, "2026-10.json").read_text(encoding="utf-8"))
    november = json.loads(month_path(tmp_path).read_text(encoding="utf-8"))
    assert [game["uuid"] for game in october["games"]] == [archive_game(1)["uuid"]]
    assert [game["uuid"] for game in november["games"]] == [other["uuid"]]
    assert october["games"][0]["end_time"] == int(OCTOBER_END.timestamp())
    assert october["games"][0]["analysis"]["state"] == "ready"
    assert numbered(GameStore(tmp_path).games()) == [2, 1]


def test_a_game_that_moves_with_other_moves_loses_its_analysis(store, analysed, tmp_path):
    store.add(reported(end_time=int(OCTOBER_END.timestamp()), pgn=OTHER_MOVES))

    [game] = store.games()
    assert game.analysis is None
    assert json.loads(month_path(tmp_path).read_text(encoding="utf-8"))["games"] == []
    assert numbered(GameStore(tmp_path).games()) == [1]


def stored_by_file(tmp_path: Path) -> dict[str, list[int]]:
    """The numbers of the games in each month file, by its name."""
    return {
        path.name: numbered(
            Game.model_validate(game)
            for game in json.loads(path.read_text(encoding="utf-8"))["games"]
        )
        for path in sorted((tmp_path / "games").glob("????-??.json"))
    }


def move_that_fails_half_way(store, monkeypatch) -> None:
    """Move game 1 to October with the write of its earlier month failing."""
    real_save = storage_module._save
    writes = []

    def second_write_fails(document, games):
        writes.append(document)
        if len(writes) == 2:
            raise DataFileError("disk full")
        real_save(document, games)

    monkeypatch.setattr(storage_module, "_save", second_write_fails)
    with pytest.raises(DataFileError):
        store.add(reported(end_time=int(OCTOBER_END.timestamp())))
    monkeypatch.setattr(storage_module, "_save", real_save)


def test_a_move_that_fails_half_way_leaves_the_game_in_both_months(
    store, analysed, tmp_path, monkeypatch
):
    move_that_fails_half_way(store, monkeypatch)

    assert stored_by_file(tmp_path) == {"2026-10.json": [1], NOVEMBER_FILE: [1]}


@pytest.mark.parametrize(
    ("ended", "kept_in"),
    [(OCTOBER_END, "2026-10.json"), (None, NOVEMBER_FILE)],
    ids=["in the month it moved to", "in its earlier month"],
)
@pytest.mark.parametrize("restarted", [False, True], ids=["running", "after a restart"])
def test_a_game_left_in_two_months_is_kept_in_the_month_it_is_reported_in_next(
    store, analysed, tmp_path, monkeypatch, ended, kept_in, restarted
):
    move_that_fails_half_way(store, monkeypatch)
    if restarted:
        store = GameStore(tmp_path)
    fields = {} if ended is None else {"end_time": int(ended.timestamp())}

    store.add(reported(**fields))

    assert stored_by_file(tmp_path) == {"2026-10.json": [], NOVEMBER_FILE: []} | {kept_in: [1]}
    [game] = store.games()
    assert game.analysis.state == "ready"
    assert numbered(GameStore(tmp_path).games()) == [1]


def test_a_copy_written_into_a_month_already_read_goes_at_the_next_addition(
    store, analysed, tmp_path
):
    store.add(collected(archive_game(2, ended=datetime(2026, 10, 5, tzinfo=UTC))))
    # The store has read October since, and knows which games it holds.
    store.add(reported())
    october_path = month_path(tmp_path, "2026-10.json")
    october = json.loads(october_path.read_text(encoding="utf-8"))
    november = json.loads(month_path(tmp_path).read_text(encoding="utf-8"))
    stale = november["games"][0] | {"end_time": int(OCTOBER_END.timestamp())}
    october["games"].append(stale)
    october_path.write_text(json.dumps(october), encoding="utf-8")

    store.add(reported())

    assert stored_by_file(tmp_path) == {"2026-10.json": [2], NOVEMBER_FILE: [1]}


def month_files_read_by(addition, tmp_path, monkeypatch) -> int:
    """How many times `addition` reads a month file of the store at `tmp_path`."""
    directory = tmp_path / "games"
    reads = []
    real_read_text = Path.read_text

    def counted(path, *args, **kwargs):
        if path.parent == directory and path.name != "sync.json":
            reads.append(path.name)
        return real_read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", counted)
    addition()
    monkeypatch.setattr(Path, "read_text", real_read_text)
    return len(reads)


def test_an_addition_reads_as_many_month_files_however_many_months_are_stored(
    store, tmp_path, monkeypatch
):
    """The cost of a synchronisation does not grow with the months collected."""
    number = iter(range(100, 1000))

    def additions() -> tuple[int, int]:
        again = month_files_read_by(
            lambda: store.add(collected(archive_game(1))), tmp_path, monkeypatch
        )
        new = month_files_read_by(
            lambda: store.add(collected(archive_game(next(number)))), tmp_path, monkeypatch
        )
        return again, new

    store.add(collected(archive_game(1)))
    with_one_month = additions()
    earlier_months = [
        datetime(year, month, 5, tzinfo=UTC) for year in (2024, 2025) for month in range(1, 13)
    ]
    store.add(collected(*(archive_game(next(number), ended=ended) for ended in earlier_months)))
    with_many_months = additions()

    assert len(list((tmp_path / "games").glob("????-??.json"))) == 25
    assert with_many_months == with_one_month


def test_games_of_several_months_are_replaced_in_one_addition(store, tmp_path):
    first = archive_game(1, ended=datetime(2026, 10, 5, tzinfo=UTC))
    second = archive_game(2)
    store.add(collected(first, second))
    first["white"]["rating"] = 1111
    second["white"]["rating"] = 2222

    result = store.add(collected(first, second))

    assert sorted(numbered(result.replaced)) == [1, 2]
    assert sorted(game.white.rating for game in store.games()) == [1111, 2222]


def test_a_file_that_cannot_be_read_is_not_written_over_by_a_replacement(
    store, analysed, tmp_path
):
    path = month_path(tmp_path)
    damaged = path.read_bytes().replace(b'"rating": 1000', b'"rating": "x"', 1)
    assert damaged != path.read_bytes()
    path.write_bytes(damaged)
    entry = archive_game(1)
    entry["white"]["rating"] = 1234

    with pytest.raises(DataFileError, match=NOVEMBER_FILE):
        store.add(collected(entry))

    assert path.read_bytes() == damaged


def test_a_game_is_not_moved_into_a_file_that_cannot_be_read(store, analysed, tmp_path):
    before = month_path(tmp_path).read_bytes()
    october = month_path(tmp_path, "2026-10.json")
    october.write_text('{"schema_version": 2, "games": [{"uuid": "x"', encoding="utf-8")

    with pytest.raises(DataFileError, match="2026-10.json"):
        store.add(reported(end_time=int(OCTOBER_END.timestamp())))

    assert october.read_text(encoding="utf-8").endswith('{"uuid": "x"')
    assert month_path(tmp_path).read_bytes() == before
    assert numbered(store.games()) == [1]


def test_a_file_that_cannot_be_read_does_not_stop_the_replacement_in_another(
    store, analysed, tmp_path
):
    month_path(tmp_path, "2026-09.json").write_text('{"schema_version": 2', encoding="utf-8")
    entry = archive_game(1)
    entry["white"]["rating"] = 1234

    store.add(collected(entry))

    assert [game.white.rating for game in store.games()] == [1234]


# The accuracy that chess.com gives of a game (game accuracy specification 4.2 and 6).


def with_accuracies(white=63.44, black=86.16, number: int = 1) -> dict:
    return archive_game(number) | {"accuracies": {"white": white, "black": black}}


def accuracy_of(game: Game) -> dict | None:
    return game.summary().model_dump(mode="json")["chess_com_accuracy"]


def test_the_accuracies_of_a_real_archive_are_collected(real_games):
    games = select_games(real_games, USERNAME).games

    # Read off the captured archive, which gives them for the third and the fifth game.
    assert [accuracy_of(game) for game in games] == [
        None,
        None,
        {"white": 63.44, "black": 86.16},
        None,
        {"white": 89.81, "black": 88.01},
    ]


@pytest.mark.parametrize(
    ("white", "black"),
    [(63.44, 86.16), (90, 71), (0, 100), (55, 86.123456)],
    ids=["fractions", "whole numbers", "the bounds", "one of each, not rounded"],
)
def test_the_accuracies_are_taken_as_chess_com_gives_them(white, black):
    [game] = collected(with_accuracies(white, black))

    assert accuracy_of(game) == {"white": white, "black": black}


@pytest.mark.parametrize(
    "accuracies",
    [
        {"white": 63.44},
        {"black": 86.16},
        {"white": "63.44", "black": 86.16},
        {"white": 63.44, "black": None},
        {"white": True, "black": 86.16},
        {"white": 101, "black": 86.16},
        {"white": 63.44, "black": -0.5},
        {"white": float("nan"), "black": 86.16},
        {},
        None,
        "63.44",
        [63.44, 86.16],
    ],
    ids=[
        "white alone",
        "black alone",
        "text",
        "one side null",
        "a truth value",
        "101",
        "below 0",
        "no number",
        "empty",
        "null",
        "not an object",
        "a list",
    ],
)
def test_accuracies_of_an_unexpected_shape_leave_the_game_without_them(accuracies, caplog):
    with caplog.at_level(logging.DEBUG):
        selected = select_games([archive_game(1) | {"accuracies": accuracies}], USERNAME)

    assert (numbered(selected.games), selected.unreadable) == ([1], 0)
    assert accuracy_of(selected.games[0]) is None
    assert caplog.records == []


def test_a_game_without_the_field_has_no_accuracy_of_chess_com():
    [game] = collected(archive_game(1))

    assert accuracy_of(game) is None


def test_the_accuracy_is_kept_in_the_month_file(store, tmp_path):
    store.add(collected(with_accuracies()))

    [stored] = json.loads(month_path(tmp_path).read_text(encoding="utf-8"))["games"]
    assert stored["chess_com_accuracy"] == {"white": 63.44, "black": 86.16}
    [game] = GameStore(tmp_path).games()
    assert accuracy_of(game) == {"white": 63.44, "black": 86.16}


def test_a_month_file_from_before_the_accuracy_is_read_as_it_is(store, analysed, tmp_path):
    path = month_path(tmp_path)
    content = json.loads(path.read_text(encoding="utf-8"))
    del content["games"][0]["chess_com_accuracy"]
    path.write_text(json.dumps(content), encoding="utf-8")
    before = path.read_bytes()
    restarted = GameStore(tmp_path)

    [game] = restarted.games()
    assert (accuracy_of(game), game.analysis.state) == (None, "ready")
    # The archive that has no accuracy either finds nothing to change.
    assert restarted.add(reported()).replaced == []
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    ("before", "after"),
    [(None, (63.44, 86.16)), ((63.44, 86.16), (64.0, 86.16))],
    ids=["appears", "changes"],
)
def test_an_accuracy_that_appears_or_changes_replaces_the_game_and_keeps_the_analysis(
    store, before, after
):
    first = archive_game(1) if before is None else with_accuracies(*before)
    [original] = collected(first)
    store.add([original])
    store.change(original, found_out)

    result = store.add(collected(with_accuracies(*after)))

    [game] = store.games()
    assert result.replaced == [game]
    assert accuracy_of(game) == {"white": after[0], "black": after[1]}
    assert game.analysis == found_out(original).analysis
    assert (game.opening_id, game.variant_key) == ("english", "Partia angielska 1...e5")


def test_the_same_accuracy_leaves_the_file_unwritten(store, tmp_path, monkeypatch):
    store.add(collected(with_accuracies()))
    modified = month_path(tmp_path).stat().st_mtime_ns
    monkeypatch.setattr(
        storage_module, "_save", lambda *_: pytest.fail("a file without a change was written")
    )

    result = store.add(collected(with_accuracies()))

    assert (result.added, result.replaced) == ([], [])
    assert month_path(tmp_path).stat().st_mtime_ns == modified


def test_the_months_with_games_are_named(store, tmp_path):
    store.add(
        collected(
            archive_game(1, ended=datetime(2026, 11, 5, tzinfo=UTC)),
            archive_game(2, ended=datetime(2025, 12, 31, 23, 59, tzinfo=UTC)),
            archive_game(3, ended=datetime(2026, 11, 20, tzinfo=UTC)),
        )
    )
    # A file whose games all moved away, and one that cannot be read.
    month_path(tmp_path, "2026-09.json").write_text(
        '{"schema_version": 2, "games": []}', encoding="utf-8"
    )
    month_path(tmp_path, "2026-08.json").write_text("half a fi", encoding="utf-8")

    assert [str(month) for month in store.months_with_games()] == ["2025-12", "2026-11"]

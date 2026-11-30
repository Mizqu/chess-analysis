import json
import os

import pytest
from repertoire_fakes import CARO_KANN, ENGLISH, Engine, Explorer, board_after, build

from chess_analysis.config import Opening
from chess_analysis.repertoire.storage import Choice, DataFileError, RepertoireStore
from chess_analysis.repertoire.variants import PlayedGame


@pytest.fixture
def store(tmp_path) -> RepertoireStore:
    return RepertoireStore(tmp_path)


def repertoire(**moves):
    explorer = Explorer()
    explorer.add("c4", **(moves or {"e5": 1000}))
    return build(explorer, Engine())


def test_a_saved_repertoire_is_loaded_again(store, tmp_path):
    built = repertoire()

    store.save(built)

    assert RepertoireStore(tmp_path).load(ENGLISH) == built
    stored = json.loads((tmp_path / "repertoires" / "english.json").read_text(encoding="utf-8"))
    assert stored["schema_version"] == 3


def test_the_mark_of_a_variant_added_by_the_user_s_games_is_kept(store, tmp_path):
    explorer = Explorer()
    explorer.add("c4", e5=1000)
    key = "English Opening 1...b6"
    own = [PlayedGame(key, tuple(board_after("c4 b6").move_stack))] * 3
    built = build(explorer, Engine(), own_games=own)

    store.save(built)

    loaded = RepertoireStore(tmp_path).load(ENGLISH)
    assert loaded == built
    assert [variant.from_own_games for variant in loaded.variants] == [False, True]


@pytest.mark.parametrize(
    ("version", "absent"),
    [
        # Before the user's games added variants.
        (2, []),
        # Before the saved choices were assessed.
        (1, ["assessed_choices"]),
    ],
)
def test_a_repertoire_of_an_earlier_version_is_still_loaded(store, tmp_path, version, absent):
    built = repertoire()
    store.save(built)
    path = tmp_path / "repertoires" / "english.json"
    stored = json.loads(path.read_text(encoding="utf-8"))
    stored["schema_version"] = version
    for name in absent:
        del stored["repertoire"][name]
    for variant in stored["repertoire"]["variants"]:
        del variant["from_own_games"]
    path.write_text(json.dumps(stored), encoding="utf-8")

    loaded = store.load(ENGLISH)

    assert loaded == built
    assert not any(variant.from_own_games for variant in loaded.variants)


def test_an_opening_without_a_repertoire_loads_nothing(store):
    store.save(repertoire())

    assert store.load(CARO_KANN) is None


@pytest.mark.parametrize(
    "changed",
    [
        ENGLISH.model_copy(update={"moves": ["d4"]}),
        ENGLISH.model_copy(update={"color": "black"}),
    ],
)
def test_a_repertoire_of_an_opening_configured_differently_is_not_loaded(store, changed: Opening):
    store.save(repertoire())

    assert store.load(changed) is None


@pytest.mark.parametrize(
    "content",
    [
        b"{",
        b"\xff\xfe",
        b"[]",
        b'{"schema_version": 4, "repertoire": {}}',
        b'{"schema_version": 3, "repertoire": {}}',
        b'{"schema_version": 2, "repertoire": {}}',
        b'{"schema_version": 2}',
    ],
)
def test_an_unusable_repertoire_file_counts_as_not_built(store, tmp_path, content):
    store.save(repertoire())
    (tmp_path / "repertoires" / "english.json").write_bytes(content)

    assert store.load(ENGLISH) is None


def test_a_failed_write_keeps_the_previous_repertoire(store, monkeypatch):
    previous = repertoire()
    store.save(previous)

    def refuse(source, target):
        raise PermissionError("locked")

    monkeypatch.setattr(os, "replace", refuse)
    with pytest.raises(OSError):
        store.save(repertoire(c5=1000))

    assert store.load(ENGLISH) == previous


def test_choices_are_kept_for_a_position_whatever_its_move_counters(store, tmp_path):
    position = board_after("c4 e5")
    later = position.copy()
    later.halfmove_clock, later.fullmove_number = 6, 9

    store.set_choice("english", position, position.parse_san("g3"))
    store.set_choice("english", later, later.parse_san("Nf3"))

    # With the move number of the latest save.
    saved = Choice(move="g1f3", move_number=9)
    assert RepertoireStore(tmp_path).choices("english") == {position.epd(): saved}
    stored = json.loads((tmp_path / "choices" / "english.json").read_text(encoding="utf-8"))
    assert stored == {
        "schema_version": 2,
        "choices": {position.epd(): {"move": "g1f3", "move_number": 9}},
    }


def test_choices_saved_without_move_numbers_are_kept(store, tmp_path):
    old, new = board_after("c4 e5"), board_after("c4 e5 g3 Nc6")
    path = tmp_path / "choices" / "english.json"
    path.parent.mkdir()
    path.write_text(
        json.dumps({"schema_version": 1, "choices": {old.epd(): "g2g3"}}), encoding="utf-8"
    )
    unnumbered = Choice(move="g2g3", move_number=None)
    assert store.choices("english") == {old.epd(): unnumbered}

    store.set_choice("english", new, new.parse_san("Nf3"))

    assert RepertoireStore(tmp_path).choices("english") == {
        old.epd(): unnumbered,
        new.epd(): Choice(move="g1f3", move_number=3),
    }
    assert json.loads(path.read_text(encoding="utf-8"))["schema_version"] == 2


def test_a_removed_choice_is_gone_and_the_others_stay(store):
    first, second = board_after("c4 e5"), board_after("c4 c5")
    store.set_choice("english", first, first.parse_san("g3"))
    store.set_choice("english", second, second.parse_san("Nc3"))

    store.set_choice("english", first, None)
    store.set_choice("english", first, None)

    assert store.choices("english") == {second.epd(): Choice(move="b1c3", move_number=2)}


def test_each_opening_has_its_own_choices(store):
    position = board_after("c4 e5")
    store.set_choice("english", position, position.parse_san("g3"))

    assert store.choices("caro-kann") == {}


@pytest.mark.parametrize(
    "content",
    [
        "{",
        '{"schema_version": 3, "choices": {}}',
        '{"schema_version": 2, "choices": '
        '{"rnbqkbnr/pppp1ppp/8/4p3/2P5/8/PP1PPPPP/RNBQKBNR w KQkq -": "g2g3"}}',
        '{"schema_version": 2, "choices": '
        '{"rnbqkbnr/pppp1ppp/8/4p3/2P5/8/PP1PPPPP/RNBQKBNR w KQkq -": '
        '{"move": "g2g3", "move_number": 0}}}',
        # No game reaches a position without kings, and the engine cannot analyse it.
        '{"schema_version": 1, "choices": {"8/8/8/8/8/8/P7/8 w - -": "a2a3"}}',
        '{"schema_version": 1, "choices": []}',
        '{"schema_version": 1, "choices": {"not a position": "g2g3"}}',
        '{"schema_version": 1, "choices": '
        '{"rnbqkbnr/pppp1ppp/8/4p3/2P5/8/PP1PPPPP/RNBQKBNR w KQkq -": "g2g5"}}',
    ],
)
def test_an_unusable_choice_file_is_reported_and_not_overwritten(store, tmp_path, content):
    path = tmp_path / "choices" / "english.json"
    path.parent.mkdir()
    path.write_text(content, encoding="utf-8")
    position = board_after("c4 e5")

    with pytest.raises(DataFileError) as caught:
        store.choices("english")
    with pytest.raises(DataFileError):
        store.set_choice("english", position, position.parse_san("g3"))

    assert str(path) in str(caught.value)
    assert path.read_text(encoding="utf-8") == content

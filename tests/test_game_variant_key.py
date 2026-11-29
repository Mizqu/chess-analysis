"""The variant key of a game (games specification 4.9.5, study specification 4.2 items 3-4)."""

import pytest
from repertoire_fakes import CARO_KANN, ENGLISH, SETTINGS, Engine, Explorer, board_after, build

from chess_analysis.config import Opening, RepertoireConfig
from chess_analysis.repertoire.variants import game_variant_key

SPLIT = 3


def english() -> Explorer:
    explorer = Explorer()
    explorer.name("c4", "English Opening")
    explorer.add("c4", e5=600, c5=400)
    return explorer


def key(explorer: Explorer, sans: str, opening: Opening = ENGLISH, split_move: int = SPLIT) -> str:
    lengths = {"split_move": split_move, "target_move": split_move}
    settings = RepertoireConfig(**(SETTINGS | lengths))
    moves = list(board_after(sans).move_stack)
    return game_variant_key(opening, moves, settings, explorer.statistics)


def test_the_first_name_with_a_colon_gives_the_key_up_to_its_comma():
    explorer = english()
    explorer.name("c4 e5", "English Opening: King's English, Two Knights")
    explorer.name("c4 e5 Nc3", "English Opening: Another Variation")

    assert key(explorer, "c4 e5 Nc3 Nf6") == "English Opening: King's English"


def test_a_game_of_the_family_alone_is_keyed_by_the_opponent_s_first_reply():
    assert key(english(), "c4 e5 Nc3") == "English Opening 1...e5"


def test_the_deepest_name_without_a_colon_comes_with_the_opponent_s_first_reply():
    explorer = english()
    explorer.add("c4 e5", Nc3=1000)
    explorer.name("c4 e5 Nc3", "Reversed Sicilian")

    assert key(explorer, "c4 e5 Nc3 Nf6") == "Reversed Sicilian 1...e5"


def test_a_user_who_plays_black_has_the_opponent_s_reply_with_its_number():
    explorer = Explorer()
    explorer.name("e4 c6", "Caro-Kann Defense")
    explorer.add("e4 c6", d4=1000)

    assert key(explorer, "e4 c6 d4 d5", CARO_KANN) == "Caro-Kann Defense 2.d4"


def test_an_opening_without_a_name_uses_the_configured_one():
    explorer = Explorer()

    assert key(explorer, "c4 e5") == "Partia angielska 1...e5"


def test_a_game_without_a_reply_of_the_opponent_has_the_family_alone():
    assert key(english(), "c4") == "English Opening"


@pytest.mark.parametrize(
    ("named", "expected"),
    [
        # The position after the move that reaches the split move still names the game.
        ("c4 e5 Nc3 Nf6 g3", "English Opening: Deep"),
        # Black's move of the split move number is the last one counted.
        ("c4 e5 Nc3 Nf6 g3 d5", "English Opening: Deep"),
        # A later one is not.
        ("c4 e5 Nc3 Nf6 g3 d5 cxd5", "English Opening 1...e5"),
    ],
)
def test_the_positions_up_to_the_split_move_name_a_game(named, expected):
    explorer = english()
    for before, move in (
        ("c4 e5", "Nc3"),
        ("c4 e5 Nc3", "Nf6"),
        ("c4 e5 Nc3 Nf6", "g3"),
        ("c4 e5 Nc3 Nf6 g3", "d5"),
        ("c4 e5 Nc3 Nf6 g3 d5", "cxd5"),
    ):
        explorer.add(before, **{move: 1000})
    explorer.name(named, "English Opening: Deep")

    assert key(explorer, "c4 e5 Nc3 Nf6 g3 d5 cxd5 Nxd5") == expected


def test_no_position_after_the_split_move_is_asked_about():
    explorer = english()
    for before, move in (("c4 e5", "Nc3"), ("c4 e5 Nc3", "Nf6"), ("c4 e5 Nc3 Nf6", "g3")):
        explorer.add(before, **{move: 1000})

    key(explorer, "c4 e5 Nc3 Nf6 g3 d5", split_move=2)

    assert explorer.requested("c4 e5 Nc3") == 1
    assert explorer.requested("c4 e5 Nc3 Nf6") == 0


def test_no_position_is_asked_about_after_one_that_nobody_has_played_from():
    explorer = english()

    key(explorer, "c4 e5 Nc3 Nf6 g3 d5")

    assert explorer.requested("c4 e5") == 1
    assert explorer.requested("c4 e5 Nc3") == 0


@pytest.mark.parametrize("reply", ["e5", "c5", "Nf6"])
def test_a_game_along_a_main_line_has_the_key_of_that_variant(reply):
    explorer = Explorer()
    explorer.name("c4", "English Opening")
    explorer.add("c4", e5=500, c5=300, Nf6=200)
    explorer.add("c4 e5", Nc3=1000)
    explorer.add("c4 c5", Nc3=1000)
    explorer.add("c4 Nf6", Nc3=1000)
    explorer.name("c4 e5", "English Opening: King's English, Main")
    explorer.name("c4 c5 Nc3", "English Opening: Symmetrical Variation")
    repertoire = build(explorer, Engine())
    variants = {variant.moves[0].san: variant for variant in repertoire.variants}

    sans_of_line = " ".join(move.san for move in variants[reply].moves)

    assert key(explorer, f"c4 {sans_of_line}", split_move=2) == variants[reply].name

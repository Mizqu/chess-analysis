"""Rule 4.2 of the specification: the variants of a repertoire and their main lines."""

import pytest
from chess.engine import Mate
from repertoire_fakes import (
    CARO_KANN,
    ENGLISH,
    Engine,
    Explorer,
    board_after,
    build,
    line_text,
)

from chess_analysis.config import Opening

FAMILY = "English Opening"


def english() -> Explorer:
    """An explorer that names the position after 1.c4."""
    explorer = Explorer()
    explorer.name("c4", FAMILY)
    return explorer


def shares(repertoire) -> dict[str, float]:
    return {variant.name: pytest.approx(variant.share) for variant in repertoire.variants}


def names(repertoire) -> list[str]:
    return [variant.name for variant in repertoire.variants]


@pytest.mark.parametrize(
    ("common", "rare", "expanded"),
    [
        (900, 100, True),
        # 99 games are too few, whatever the share.
        (400, 99, False),
        # 150 of 4050 games: a share of 0.037.
        (3900, 150, False),
    ],
)
def test_an_opponent_move_below_a_threshold_ends_its_path(common, rare, expanded):
    explorer = english()
    explorer.add("c4", e5=common, b6=rare)
    explorer.add("c4 b6", Nc3=1000)
    explorer.add("c4 b6 Nc3", Bb7=1000)
    explorer.name("c4 b6 Nc3", "English Opening: Deeper Defense")

    repertoire = build(explorer, Engine(), split_move=3, target_move=3)

    # The name two plies further counts only if the path goes on past 1...b6.
    below = "English Opening: Deeper Defense" if expanded else "English Opening 1...b6"
    assert shares(repertoire) == {
        "English Opening 1...e5": pytest.approx(common / (common + rare)),
        below: pytest.approx(rare / (common + rare)),
    }
    assert repertoire.coverage == pytest.approx(1)


@pytest.mark.parametrize(
    ("min_path_share", "name"),
    [(0.1, "English Opening: Deeper Defense"), (0.11, "English Opening 1...b6")],
)
def test_a_position_is_expanded_only_while_its_path_is_probable_enough(min_path_share, name):
    explorer = english()
    explorer.add("c4", e5=900, b6=100)
    explorer.add("c4 b6", Nc3=1000)
    explorer.add("c4 b6 Nc3", Bb7=1000)
    explorer.name("c4 b6 Nc3", "English Opening: Deeper Defense")

    repertoire = build(
        explorer, Engine(), split_move=3, target_move=3, min_path_share=min_path_share
    )

    assert names(repertoire) == ["English Opening 1...e5", name]


def one_line() -> Explorer:
    explorer = english()
    explorer.add("c4", e5=1000)
    explorer.add("c4 e5", Nc3=1000)
    explorer.add("c4 e5 Nc3", Nf6=1000)
    explorer.add("c4 e5 Nc3 Nf6", g3=1000)
    return explorer


@pytest.mark.parametrize(
    ("named", "name"),
    [
        ("c4 e5 Nc3 Nf6", "English Opening: Four Knights"),
        # Beyond the split move, which ends after Black's second move.
        ("c4 e5 Nc3 Nf6 g3", "English Opening 1...e5"),
    ],
)
def test_names_count_up_to_the_split_move(named, name):
    explorer = one_line()
    explorer.name(named, "English Opening: Four Knights")

    repertoire = build(explorer, Engine(), split_move=2, target_move=3)

    assert names(repertoire) == [name]


@pytest.mark.parametrize(
    ("position_names", "key"),
    [
        # The first name with a colon wins over a deeper one.
        (
            {
                "c4 e5": "English Opening: King's English Variation",
                "c4 e5 Nc3 Nf6": "English Opening: Four Knights",
            },
            "English Opening: King's English Variation",
        ),
        # A later name with a colon wins over an earlier one without it.
        (
            {"c4 e5": "King's English", "c4 e5 Nc3": "English Opening: Reversed Sicilian"},
            "English Opening: Reversed Sicilian",
        ),
        # The part before the first comma is the key.
        (
            {"c4 e5": "English Opening: King's English Variation, Two Knights, Reversed"},
            "English Opening: King's English Variation",
        ),
        # A family alone does not tell variants apart.
        ({"c4 e5": "English Opening"}, "English Opening 1...e5"),
        ({}, "English Opening 1...e5"),
        # Without a colon the deepest name counts.
        ({"c4 e5": "King's English", "c4 e5 Nc3": "Reti Opening"}, "Reti Opening 1...e5"),
    ],
)
def test_the_variant_key_comes_from_the_names_on_the_path(position_names, key):
    explorer = one_line()
    for line, name in position_names.items():
        explorer.name(line, name)

    assert names(build(explorer, Engine())) == [key]


def test_the_key_of_a_white_reply_is_numbered_with_one_dot():
    explorer = Explorer()
    explorer.name("e4 c6", "Caro-Kann Defense")
    explorer.add("e4 c6", Nf3=1000)

    assert names(build(explorer, Engine(), CARO_KANN)) == ["Caro-Kann Defense 2.Nf3"]


@pytest.mark.parametrize(
    ("earlier_name", "key"),
    [
        ("King's Pawn Game", "King's Pawn Game 2.Nf3"),
        (None, "Obrona Caro-Kann 2.Nf3"),
    ],
)
def test_the_family_of_an_unnamed_start_comes_from_the_opening_moves(earlier_name, key):
    explorer = Explorer()
    if earlier_name:
        explorer.name("e4", earlier_name)
    explorer.add("e4 c6", Nf3=1000)

    assert names(build(explorer, Engine(), CARO_KANN)) == [key]


def test_path_probability_multiplies_the_opponent_shares_and_keys_add_up():
    explorer = english()
    explorer.add("c4", e5=600, c5=400)
    explorer.add("c4 e5", Nc3=1000)
    explorer.add("c4 e5 Nc3", Nf6=500, Nc6=300, d6=200)
    explorer.name("c4 e5 Nc3 Nf6", "English Opening: Two Knights, First")
    explorer.name("c4 e5 Nc3 Nc6", "English Opening: Two Knights, Second")
    explorer.name("c4 e5 Nc3 d6", "English Opening: Old Indian")
    explorer.name("c4 c5", "English Opening: Symmetrical Variation")

    repertoire = build(explorer, Engine(), split_move=2, target_move=2)

    assert shares(repertoire) == {
        "English Opening: Two Knights": pytest.approx(0.48),
        "English Opening: Symmetrical Variation": pytest.approx(0.4),
        "English Opening: Old Indian": pytest.approx(0.12),
    }
    assert names(repertoire) == [
        "English Opening: Two Knights",
        "English Opening: Symmetrical Variation",
        "English Opening: Old Indian",
    ]


def four_replies() -> Explorer:
    explorer = english()
    explorer.add("c4", e5=400, c5=300, Nf6=150, e6=150)
    explorer.name("c4 e5", "English Opening: King's English")
    explorer.name("c4 c5", "English Opening: Symmetrical")
    explorer.name("c4 Nf6", "English Opening: Beta")
    explorer.name("c4 e6", "English Opening: Alpha")
    return explorer


def test_the_most_probable_variants_are_chosen_and_a_tie_goes_by_name():
    repertoire = build(four_replies(), Engine(), variant_count=3)

    assert names(repertoire) == [
        "English Opening: King's English",
        "English Opening: Symmetrical",
        "English Opening: Alpha",
    ]
    assert repertoire.coverage == pytest.approx(0.85)
    assert repertoire.requested_variants == 3


def test_sums_that_are_equal_are_a_tie():
    explorer = english()
    # Alpha gathers 0.1 and 0.2, Aardvark 0.3: in floating point 0.1 + 0.2 is more.
    explorer.add("c4", e5=400, Nf6=100, e6=200, c5=300)
    explorer.name("c4 e5", "English Opening: King's English")
    explorer.name("c4 Nf6", "English Opening: Alpha, First")
    explorer.name("c4 e6", "English Opening: Alpha, Second")
    explorer.name("c4 c5", "English Opening: Aardvark")

    repertoire = build(explorer, Engine(), variant_count=2)

    assert names(repertoire) == ["English Opening: King's English", "English Opening: Aardvark"]


def test_fewer_groups_than_variants_give_fewer_variants():
    repertoire = build(four_replies(), Engine(), variant_count=5)

    assert len(repertoire.variants) == 4
    assert repertoire.requested_variants == 5
    assert repertoire.coverage == pytest.approx(1)
    assert len({variant.id for variant in repertoire.variants}) == 4


def test_a_variant_keeps_its_id_when_its_share_and_line_change():
    first = build(four_replies(), Engine())
    changed = four_replies()
    changed.add("c4", e5=400, c5=500)

    second = build(changed, Engine())

    ids = {variant.name: variant.id for variant in first.variants}
    assert all(ids[variant.name] == variant.id for variant in second.variants)


def branching(second: int, third: int) -> Explorer:
    """One variant: 2...Nf6 with one path below it, 2...Nc6 with three."""
    explorer = english()
    explorer.name("c4 e5", "English Opening: King's English")
    explorer.add("c4", e5=1000)
    explorer.add("c4 e5", Nc3=1000)
    explorer.add("c4 e5 Nc3", Nf6=second, Nc6=third)
    explorer.add("c4 e5 Nc3 Nf6", g3=1000)
    explorer.add("c4 e5 Nc3 Nc6", g3=1000)
    explorer.add("c4 e5 Nc3 Nf6 g3", d5=1000)
    explorer.add("c4 e5 Nc3 Nc6 g3", g6=340, Bc5=330, f5=330)
    return explorer


@pytest.mark.parametrize(
    ("second", "third", "line"),
    [
        # The single path below 2...Nf6 is the most probable one, but 2...Nc6 holds more.
        (450, 550, "e5 Nc3 Nc6 g3 g6"),
        (550, 450, "e5 Nc3 Nf6 g3 d5"),
        # A tie: b8c6 comes before g8f6.
        (500, 500, "e5 Nc3 Nc6 g3 g6"),
    ],
)
def test_the_main_line_follows_the_move_that_holds_most_of_the_variant(second, third, line):
    repertoire = build(branching(second, third), Engine(), split_move=3, target_move=3)

    assert [line_text(variant) for variant in repertoire.variants] == [line]


def test_the_main_line_avoids_a_move_after_which_every_path_ends_below_the_thresholds():
    explorer = branching(300, 700)
    # Seven replies with 90 games each: all below `min_move_games`.
    explorer.add(
        "c4 e5 Nc3 Nc6 g3", g6=90, Bc5=90, f5=90, d6=90, Nf6=90, Bb4=90, h6=90
    )

    repertoire = build(explorer, Engine(), split_move=3, target_move=3)

    assert line_text(repertoire.variants[0]) == "e5 Nc3 Nf6 g3 d5"


@pytest.mark.parametrize(
    ("b6", "f5", "line"),
    [
        (60, 70, "f5 g3"),
        (70, 60, "b6 g3"),
        # A tie: b7b6 comes before f7f5.
        (60, 60, "b6 g3"),
    ],
)
def test_a_variant_of_rare_moves_only_takes_its_most_probable_path(b6, f5, line):
    explorer = english()
    explorer.add("c4", e5=1000, b6=b6, f5=f5)
    explorer.add("c4 b6", g3=100)
    explorer.add("c4 f5", g3=100)
    explorer.name("c4 b6", "English Opening: Odd Defense")
    explorer.name("c4 f5", "English Opening: Odd Defense")

    repertoire = build(explorer, Engine())

    odd = next(v for v in repertoire.variants if v.name == "English Opening: Odd Defense")
    assert line_text(odd) == line


def long_line() -> Explorer:
    explorer = one_line()
    explorer.add("c4 e5 Nc3 Nf6 g3", d5=600, Bb4=400)
    explorer.add("c4 e5 Nc3 Nf6 g3 d5", cxd5=(300, 0, 700), d3=(700, 0, 300))
    explorer.add("c4 e5 Nc3 Nf6 g3 d5 d3", c6=500, Be7=500)
    explorer.add("c4 e5 Nc3 Nf6 g3 d5 d3 c6", Bg2=1000)
    return explorer


def test_the_line_is_extended_to_the_target_move():
    repertoire = build(long_line(), Engine(), split_move=2, target_move=4)

    # The opponent plays the most common move, a tie going to c7c6 before f8e7;
    # the user plays the move with the better result. The line ends after Black's
    # fourth move, although the explorer goes on.
    assert line_text(repertoire.variants[0]) == "e5 Nc3 Nf6 g3 d5 d3 c6"
    assert [own.ply for own in repertoire.variants[0].own_positions] == [1, 3, 5, 7]


def test_the_moves_carry_the_positions_they_lead_to():
    repertoire = build(long_line(), Engine(), split_move=2, target_move=4)

    assert repertoire.start_fen == board_after("c4").fen()
    assert [move.san for move in repertoire.opening_moves] == ["c4"]
    assert repertoire.opening_moves[-1].fen == repertoire.start_fen
    last = repertoire.variants[0].moves[-1]
    assert (last.uci, last.fen) == ("c7c6", board_after("c4 e5 Nc3 Nf6 g3 d5 d3 c6").fen())


@pytest.mark.parametrize(
    ("games", "line"), [(50, "e5 Nc3 Nf6 g3 d5"), (49, "e5 Nc3 Nf6 g3")]
)
def test_the_line_ends_in_a_position_with_too_few_games(games, line):
    explorer = one_line()
    explorer.add("c4 e5 Nc3 Nf6 g3", d5=games)

    repertoire = build(explorer, Engine(), split_move=2, target_move=3)

    assert line_text(repertoire.variants[0]) == line


def test_the_line_ends_where_the_explorer_has_no_games():
    repertoire = build(one_line(), Engine(), split_move=2, target_move=5)

    assert line_text(repertoire.variants[0]) == "e5 Nc3 Nf6 g3"


def test_a_start_without_games_gives_one_variant_without_moves():
    repertoire = build(english(), Engine())

    assert [(v.name, v.share, v.moves, v.low_data) for v in repertoire.variants] == [
        (FAMILY, 1.0, (), True)
    ]


def test_the_line_ends_at_a_mate():
    explorer, engine = Explorer(), Engine()
    opening = Opening(id="grob", name="Atak Groba", moves=["f3", "e5", "g4"], color="black")
    explorer.add("f3 e5 g4", Qh4=1000)
    engine.rate("f3 e5 g4", Qh4=Mate(1))

    repertoire = build(explorer, engine, opening, split_move=5, target_move=8)

    variant = repertoire.variants[0]
    assert line_text(variant) == "Qh4#"
    assert [own.ply for own in variant.own_positions] == [0]
    assert explorer.requested("f3 e5 g4 Qh4") == 0


@pytest.mark.parametrize(("min_move", "low_data"), [(2, False), (3, True)])
def test_a_line_shorter_than_the_minimum_is_marked(min_move, low_data):
    # Five plies from the initial position: two full moves.
    repertoire = build(one_line(), Engine(), min_move=min_move, target_move=3, split_move=2)

    assert [variant.low_data for variant in repertoire.variants] == [low_data]


def test_the_same_data_give_the_same_repertoire():
    first = build(branching(500, 500), Engine(), split_move=3, target_move=3)

    assert build(branching(500, 500), Engine(), split_move=3, target_move=3) == first


def test_a_position_that_is_not_expanded_is_not_requested():
    explorer = english()
    explorer.add("c4", e5=980, b6=20)
    explorer.add("c4 e5", Nc3=1000)
    explorer.add("c4 e5 Nc3", Nf6=1000)
    explorer.add("c4 e5 Nc3 Nf6", g3=1000)

    build(explorer, Engine(), split_move=2, target_move=2)

    # Past the split move, and past the end of a path of a rare move.
    assert explorer.requested("c4 e5 Nc3 Nf6 g3") == 0
    assert explorer.requested("c4 b6 Nc3") == 0


@pytest.mark.parametrize("refresh", [False, True])
def test_every_position_is_asked_for_once_with_the_refresh_setting(refresh):
    explorer = Explorer()
    explorer.add("c4", e5=500, Nf6=500)
    explorer.add("c4 e5", Nc3=1000)
    explorer.add("c4 Nf6", Nc3=1000)
    explorer.add("c4 e5 Nc3", Nf6=1000)
    explorer.add("c4 Nf6 Nc3", e5=1000)

    build(explorer, Engine(), split_move=3, target_move=3, refresh=refresh)

    positions = [position for position, _ in explorer.requests]
    assert board_after("c4 e5 Nc3 Nf6").epd() in positions
    assert len(positions) == len(set(positions))
    assert {asked for _, asked in explorer.requests} == {refresh}


def test_progress_runs_through_the_stages():
    reports = []

    build(four_replies(), Engine(), ENGLISH, report=reports.append)

    stages = [report.stage for report in reports]
    assert stages == sorted(stages, key=["tree", "lines", "mistakes"].index)
    tree = [report for report in reports if report.stage == "tree"]
    assert [report.total for report in tree] == [100] * len(tree)
    assert (tree[0].done, tree[-1].done) == (0, 100)
    assert [report.done for report in tree] == sorted(report.done for report in tree)
    for stage in ("lines", "mistakes"):
        done = [(r.done, r.total) for r in reports if r.stage == stage]
        assert done == [(count, 4) for count in range(5)]

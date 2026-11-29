"""Rule 4.13: the variants that the user's own games add to a repertoire."""

import pytest
from repertoire_fakes import Engine, Explorer, board_after, build, line_text

from chess_analysis.repertoire.variants import PlayedGame

FAMILY = "English Opening"
E5 = "English Opening 1...e5"
C5 = "English Opening 1...c5"
OWN = "English Opening: Own Defense"
OTHER = "English Opening: Another Defense"


def english() -> Explorer:
    """Two variants after 1.c4: 1...e5 with 0.6 of the games and 1...c5 with 0.4."""
    explorer = Explorer()
    explorer.name("c4", FAMILY)
    explorer.add("c4", e5=600, c5=400)
    explorer.add("c4 e5", Nc3=1000)
    explorer.add("c4 c5", Nc3=1000)
    return explorer


def games(key: str, line: str, count: int = 1) -> list[PlayedGame]:
    """`count` games of the variant `key` that played the SAN moves of `line`."""
    return [PlayedGame(key, tuple(board_after(line).move_stack))] * count


def build_with(own_games: list[PlayedGame], explorer: Explorer | None = None, **changes):
    settings = {"variant_count": 1, "split_move": 3, "target_move": 3} | changes
    return build(explorer or english(), Engine(), own_games=own_games, **settings)


def added(repertoire):
    """The one variant that the games added."""
    [variant] = [variant for variant in repertoire.variants if variant.from_own_games]
    return variant


def described(repertoire) -> list[tuple[str, bool]]:
    return [(variant.name, variant.from_own_games) for variant in repertoire.variants]


@pytest.mark.parametrize(
    ("count", "minimum", "joins"),
    [(2, 3, False), (3, 3, True), (4, 3, True), (1, 1, True), (4, 5, False)],
)
def test_a_key_joins_the_repertoire_with_enough_games(count, minimum, joins):
    repertoire = build_with(games(OWN, "c4 b6", count), min_own_games=minimum)

    assert described(repertoire) == [(E5, False), *[(OWN, True)] * joins]


def test_the_games_of_a_key_are_counted_whatever_they_played():
    own = [*games(OWN, "c4 b6"), *games(OWN, "c4 g6"), *games(OWN, "c4 e6")]

    assert added(build_with(own)).name == OWN


def test_a_key_that_is_already_selected_is_not_added_again():
    own = games(E5, "c4 e5 g3 Nc6", 5)

    repertoire = build_with(own)

    assert described(repertoire) == [(E5, False)]
    assert repertoire == build_with([])


def test_added_variants_follow_the_selected_ones_by_their_games_and_then_their_names():
    own = [
        *games(OWN, "c4 b6", 3),
        *games("English Opening: Zukertort", "c4 g6", 4),
        *games(OTHER, "c4 e6", 3),
    ]

    repertoire = build_with(own, variant_count=2)

    assert described(repertoire) == [
        (E5, False),
        (C5, False),
        ("English Opening: Zukertort", True),
        (OTHER, True),
        (OWN, True),
    ]


def test_an_added_variant_has_the_explorer_share_of_its_key():
    repertoire = build_with(games(C5, "c4 c5", 3))

    assert added(repertoire).share == pytest.approx(0.4)
    assert repertoire.coverage == pytest.approx(1)


def test_a_key_that_the_explorer_tree_does_not_hold_has_no_share():
    repertoire = build_with(games(OWN, "c4 b6", 3))

    assert added(repertoire).share == 0
    assert repertoire.coverage == pytest.approx(0.6)
    # The selected variants stay the ones asked for.
    assert repertoire.requested_variants == 1


def test_the_opponent_plays_what_the_opponents_of_these_games_played_most():
    explorer = english()
    explorer.add("c4 b6", Nc3=1000)
    explorer.add("c4 b6 Nc3", e5=900, Bb7=100)
    own = [*games(OWN, "c4 b6 Nc3 Bb7", 2), *games(OWN, "c4 g6 Nc3 Bg7")]
    # Games of another key do not count.
    own += games(OTHER, "c4 g6 Nc3 Bg7", 2)

    line = added(build_with(own, explorer))

    assert line_text(line).startswith("b6 Nc3 Bb7")


@pytest.mark.parametrize(
    ("first", "second"), [("b6", "e6"), ("e6", "b6")], ids=["b6-first", "e6-first"]
)
def test_equally_common_opponent_moves_go_by_their_uci(first, second):
    own = [*games(OWN, f"c4 {first}"), *games(OWN, f"c4 {second}")]

    line = added(build_with(own, min_own_games=2))

    # b7b6 comes before e7e6.
    assert line_text(line).split()[0] == "b6"


def test_the_user_plays_the_move_of_the_repertoire_not_the_one_of_the_games():
    explorer = english()
    explorer.add("c4 b6", Nc3=(700, 0, 300), d4=(300, 0, 700))
    own = games(OWN, "c4 b6 d4 Bb7", 3)

    line = added(build_with(own, explorer))

    assert line_text(line).split()[:2] == ["b6", "Nc3"]
    assert line.own_positions[0].recommended.san == "Nc3"


def test_the_user_s_own_choice_is_played_in_an_added_variant():
    explorer = english()
    explorer.add("c4 b6", Nc3=1000)
    own = games(OWN, "c4 b6 d4 Bb7", 3)
    choices = {board_after("c4 b6").epd(): "d2d4"}

    repertoire = build(
        explorer,
        Engine(),
        own_games=own,
        choices=choices,
        variant_count=1,
        split_move=3,
        target_move=3,
    )

    assert line_text(added(repertoire)).startswith("b6 d4 Bb7")


def test_only_the_games_that_reached_a_position_say_what_is_played_in_it():
    explorer = english()
    explorer.add("c4 b6", Nc3=1000)
    # Most games answer 2.d4 with 2...Bb7, but the repertoire plays 2.Nc3.
    own = [*games(OWN, "c4 b6 d4 Bb7", 2), *games(OWN, "c4 b6 Nc3 e6")]

    line = added(build_with(own, explorer))

    assert line_text(line).startswith("b6 Nc3 e6")


def test_games_that_reached_a_position_by_another_move_order_count():
    explorer = english()
    explorer.add("c4 b6", Nc3=1000)
    explorer.add("c4 b6 Nc3 e6", d4=1000)
    own = [
        # The first move is b6, by one game more than e6.
        *games(OWN, "c4 b6 Nc3 e6 d4 Bb7", 3),
        *games(OWN, "c4 e6 Nc3 b6 d4 d5", 2),
        *games(OWN, "c4 e6 d4 b6 Nc3 d5", 2),
    ]
    own += games(OWN, "c4 b6", 2)

    line = added(build_with(own, explorer, split_move=4, target_move=4))

    # 3...d5 was played four times in this position and 3...Bb7 three times.
    assert line_text(line).startswith("b6 Nc3 e6 d4 d5")


def test_beyond_the_split_move_the_explorer_extends_the_line():
    explorer = english()
    explorer.add("c4 b6", Nc3=1000)
    explorer.add("c4 b6 Nc3", Bb7=1000)
    explorer.add("c4 b6 Nc3 Bb7", e4=1000)
    # The explorer's players answer with 3...e6, the user's opponents with 3...g6.
    explorer.add("c4 b6 Nc3 Bb7 e4", e6=900, g6=100)
    own = games(OWN, "c4 b6 Nc3 Bb7 e4 g6", 3)

    to_move_two = added(build_with(own, explorer, split_move=2, target_move=3))
    to_move_three = added(build_with(own, explorer, split_move=3, target_move=3))

    assert line_text(to_move_two) == "b6 Nc3 Bb7 e4 e6"
    assert line_text(to_move_three) == "b6 Nc3 Bb7 e4 g6"


def test_the_games_lead_the_line_where_the_explorer_has_too_few_games():
    explorer = english()
    explorer.add("c4 b6", Nc3=1000)
    # Neither opponent move is one that the explorer's players play often enough.
    explorer.add("c4 b6 Nc3", Bb7=1)
    own = games(OWN, "c4 b6 Nc3 Bb7", 3)

    line = added(build_with(own, explorer, split_move=2, target_move=4, min_move=4))

    assert line_text(line) == "b6 Nc3 Bb7"
    assert line.low_data


def test_where_no_game_has_been_the_explorer_continues_the_line():
    explorer = english()
    explorer.add("c4 b6", Nc3=1000)
    explorer.add("c4 b6 Nc3", e6=900, Bb7=100)
    explorer.add("c4 b6 Nc3 e6", e4=1000)
    # The games all left the line with 2.d4.
    own = games(OWN, "c4 b6 d4 Bb7", 3)

    line = added(build_with(own, explorer))

    assert line_text(line) == "b6 Nc3 e6 e4"


def test_an_added_variant_lists_the_opponent_s_mistakes():
    explorer = english()
    explorer.add("c4 b6", Nc3=1000)
    explorer.add("c4 b6 Nc3", Bb7=900, f5=100)
    engine = Engine()
    engine.rate("c4 b6 Nc3", f5=-300)
    own = games(OWN, "c4 b6 Nc3 Bb7", 3)

    repertoire = build(
        explorer, engine, own_games=own, variant_count=1, split_move=3, target_move=3
    )

    assert [mistake.move.san for mistake in added(repertoire).mistakes] == ["f5"]


def test_the_order_of_the_games_does_not_change_the_repertoire():
    explorer = english()
    explorer.add("c4 b6", Nc3=1000)
    own = [
        *games(OWN, "c4 b6 Nc3 Bb7"),
        *games(OWN, "c4 g6 Nc3 Bg7"),
        *games(OWN, "c4 b6 Nc3 e6"),
        *games(OTHER, "c4 e6", 3),
    ]

    assert build_with(own, explorer) == build_with(own[::-1], explorer)


def test_games_below_the_threshold_change_nothing():
    explorer = english()
    without = build_with([], explorer)
    asked = list(explorer.requests)
    explorer.requests.clear()

    below = build_with([*games(OWN, "c4 b6", 2), *games(OTHER, "c4 g6", 2)], explorer)

    assert below == without
    assert explorer.requests == asked
    assert not any(variant.from_own_games for variant in without.variants)

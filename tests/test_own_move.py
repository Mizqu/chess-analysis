"""Rules 4.1 and 4.5 of the specification: the user's move in a repertoire."""

import pytest
from chess.engine import Mate
from repertoire_fakes import ENGLISH, Engine, Explorer, board_after, build, line_text

from chess_analysis.config import Opening

# The opening moves end with the user to move, so the first line position is the user's.
WHITE_TO_MOVE = Opening(id="english", name="Partia angielska", moves=["c4", "e5"], color="white")
BLACK_TO_MOVE = Opening(id="king-pawn", name="Pion królewski", moves=["e4"], color="black")
# Centipawns relative to a level best move: a loss of 0.0294 and of 0.0303.
WITHIN_THE_LIMIT = -32
BEYOND_THE_LIMIT = -33


def own_move(explorer, engine=None, opening=WHITE_TO_MOVE, **options):
    """The user's move in the starting position of `opening`."""
    repertoire = build(explorer, engine or Engine(), opening, **options)
    return repertoire.variants[0].own_positions[0]


def played(variant) -> str:
    return variant.moves[0].san


def test_the_admissible_move_with_the_best_result_wins_over_the_most_common_one():
    explorer = Explorer()
    explorer.add("c4 e5", Nc3=(600, 0, 400), g3=(350, 0, 150))

    repertoire = build(explorer, Engine(), WHITE_TO_MOVE)

    own = repertoire.variants[0].own_positions[0]
    assert (own.ply, own.recommended.uci, own.recommended.san) == (0, "g2g3", "g3")
    assert (own.chosen, own.out_of_practice, own.warning, own.loss) == (None, False, False, 0)
    assert [(move.san, move.loss) for move in own.candidates] == [("Nc3", 0), ("g3", 0)]
    assert played(repertoire.variants[0]) == "g3"


def test_a_draw_counts_half():
    explorer = Explorer()
    # Results for White: Nc3 0.60, g3 (150 + 0.5 * 350) / 500 = 0.65.
    explorer.add("c4 e5", Nc3=(300, 0, 200), g3=(150, 350, 0))

    assert own_move(explorer).recommended.san == "g3"


def test_results_are_counted_for_black_when_the_user_plays_black():
    explorer = Explorer()
    explorer.add("e4", e5=(600, 0, 400), c5=(300, 0, 700))

    assert own_move(explorer, opening=BLACK_TO_MOVE).recommended.san == "c5"


@pytest.mark.parametrize(
    ("common", "rare", "recommended"),
    [
        # 100 of 2000 games: exactly the required share and games.
        (1900, 100, "g3"),
        (1000, 99, "Nc3"),
        # 100 of 2100 games: a share of 0.048.
        (2000, 100, "Nc3"),
    ],
)
def test_a_candidate_needs_enough_games_and_a_large_enough_share(common, rare, recommended):
    explorer = Explorer()
    explorer.add("c4 e5", Nc3=(0, common, 0), g3=(rare, 0, 0))

    own = own_move(explorer)

    assert own.recommended.san == recommended
    assert ("g3" in [move.san for move in own.candidates]) == (recommended == "g3")


@pytest.mark.parametrize(
    ("centipawns", "recommended"), [(WITHIN_THE_LIMIT, "g3"), (BEYOND_THE_LIMIT, "Nc3")]
)
def test_a_candidate_may_lose_at_most_the_allowed_amount(centipawns, recommended):
    explorer, engine = Explorer(), Engine()
    explorer.add("c4 e5", Nc3=(500, 0, 500), g3=(900, 0, 100))
    engine.rate("c4 e5", g3=centipawns)

    assert own_move(explorer, engine).recommended.san == recommended


@pytest.mark.parametrize(
    ("centipawns", "recommended"), [(WITHIN_THE_LIMIT, "c5"), (BEYOND_THE_LIMIT, "e5")]
)
def test_the_loss_is_measured_for_black_when_the_user_plays_black(centipawns, recommended):
    explorer, engine = Explorer(), Engine()
    explorer.add("e4", e5=(500, 0, 500), c5=(100, 0, 900))
    # Scores of the side to move: negative is bad for Black.
    engine.rate("e4", c5=centipawns)

    assert own_move(explorer, engine, BLACK_TO_MOVE).recommended.san == recommended


def test_the_loss_is_measured_against_the_engine_move_even_if_nobody_plays_it():
    explorer, engine = Explorer(), Engine()
    explorer.add("c4 e5", Nc3=600, g3=400)
    engine.rate("c4 e5", h3=100)

    own = own_move(explorer, engine)

    # E(100 cp) - E(0) = 0.591 - 0.5.
    assert [move.loss for move in own.candidates] == pytest.approx([0.0910, 0.0910], abs=1e-4)
    assert (own.recommended.san, own.out_of_practice, own.loss) == ("h3", True, 0)


@pytest.mark.parametrize(
    ("moves", "recommended"),
    [
        # Equal results: more games decide.
        ({"Nc3": 400, "g3": 600}, "g3"),
        # Equal results and games: b1c3 comes before g2g3.
        ({"g3": 500, "Nc3": 500}, "Nc3"),
        # 2 wins of 3 equal 4 of 6 exactly.
        ({"Nc3": (200, 0, 100), "g3": (400, 0, 200)}, "g3"),
    ],
)
def test_ties_are_broken_by_games_and_then_by_uci(moves, recommended):
    explorer = Explorer()
    explorer.add("c4 e5", **moves)

    assert own_move(explorer).recommended.san == recommended


def test_a_position_without_candidates_gets_the_engine_move_marked_as_out_of_practice():
    explorer, engine = Explorer(), Engine()
    explorer.add("c4 e5", Nc3=99, g3=99)
    engine.rate("c4 e5", d4=50)

    repertoire = build(explorer, engine, WHITE_TO_MOVE)

    own = repertoire.variants[0].own_positions[0]
    assert (own.recommended.san, own.out_of_practice, own.candidates) == ("d4", True, ())
    assert played(repertoire.variants[0]) == "d4"


def test_the_engine_finds_a_mate_before_a_popular_move():
    explorer, engine = Explorer(), Engine()
    explorer.add("c4 e5", Nc3=600)
    engine.rate("c4 e5", g3=Mate(3))

    assert own_move(explorer, engine).recommended.san == "g3"


def test_candidates_are_analysed_at_the_build_depth():
    explorer, engine = Explorer(), Engine()
    explorer.add("c4 e5", Nc3=600, g3=400)

    own_move(explorer, engine)

    assert {depth for _, depth, _ in engine.analyses} == {20}


def two_candidates():
    explorer, engine = Explorer(), Engine()
    explorer.add("c4 e5", Nc3=(600, 0, 400), g3=(700, 0, 300))
    return explorer, engine


def chosen(line: str, uci: str) -> dict[str, str]:
    return {board_after(line).epd(): uci}


def test_the_user_choice_replaces_the_recommended_move():
    explorer, engine = two_candidates()

    repertoire = build(explorer, engine, WHITE_TO_MOVE, choices=chosen("c4 e5", "b1c3"))

    own = repertoire.variants[0].own_positions[0]
    assert (own.chosen.san, own.recommended.san, own.warning, own.loss) == ("Nc3", "g3", False, 0)
    assert played(repertoire.variants[0]) == "Nc3"


@pytest.mark.parametrize(
    ("centipawns", "loss", "warned"),
    [(WITHIN_THE_LIMIT, 0.0294, False), (BEYOND_THE_LIMIT, 0.0303, True)],
)
def test_a_choice_that_loses_too_much_is_kept_with_a_warning(centipawns, loss, warned):
    explorer, engine = two_candidates()
    engine.rate("c4 e5", Nc3=centipawns)

    own = own_move(explorer, engine, choices=chosen("c4 e5", "b1c3"))

    assert own.chosen.san == "Nc3"
    assert own.loss == pytest.approx(loss, abs=1e-4)
    assert own.warning is warned


def test_a_legal_move_that_nobody_plays_can_be_chosen():
    explorer, engine = two_candidates()
    engine.rate("c4 e5", h4=-200)

    repertoire = build(explorer, engine, WHITE_TO_MOVE, choices=chosen("c4 e5", "h2h4"))

    own = repertoire.variants[0].own_positions[0]
    assert (own.chosen.san, own.recommended.san, own.warning) == ("h4", "g3", True)
    # E(0) - E(-200 cp) = 0.5 - 0.3238.
    assert own.loss == pytest.approx(0.1762, abs=1e-4)
    assert line_text(repertoire.variants[0]) == "h4"


@pytest.mark.parametrize(
    ("centipawns", "loss", "warned"),
    [(WITHIN_THE_LIMIT, 0.0294, False), (BEYOND_THE_LIMIT, 0.0303, True)],
)
def test_a_choice_off_the_main_lines_is_kept_with_its_loss_and_warning(centipawns, loss, warned):
    explorer, engine = two_candidates()
    # No line goes through this position: the opponent's only move is e5.
    engine.rate("c4 c6", h4=centipawns)

    repertoire = build(explorer, engine, WHITE_TO_MOVE, choices=chosen("c4 c6", "h2h4"))

    [assessed] = repertoire.assessed_choices
    assert (assessed.position, assessed.move) == (board_after("c4 c6").epd(), "h2h4")
    assert assessed.loss == pytest.approx(loss, abs=1e-4)
    assert assessed.warning is warned
    # The engine alone judges it.
    assert explorer.requested("c4 c6") == 0


def test_a_choice_on_a_main_line_is_assessed_like_its_position():
    explorer, engine = two_candidates()
    engine.rate("c4 e5", h4=-200)

    repertoire = build(explorer, engine, WHITE_TO_MOVE, choices=chosen("c4 e5", "h2h4"))

    own = repertoire.variants[0].own_positions[0]
    [assessed] = repertoire.assessed_choices
    assert (assessed.move, assessed.loss, assessed.warning) == ("h2h4", own.loss, True)


def test_a_repertoire_without_choices_assesses_none():
    explorer, engine = two_candidates()

    assert build(explorer, engine, WHITE_TO_MOVE).assessed_choices == ()


def test_a_choice_does_not_change_the_recommended_move_and_removing_it_restores_the_repertoire():
    explorer, engine = two_candidates()
    before = build(explorer, engine, WHITE_TO_MOVE)

    changed = build(explorer, engine, WHITE_TO_MOVE, choices=chosen("c4 e5", "h2h4"))
    restored = build(explorer, engine, WHITE_TO_MOVE)

    assert changed.variants[0].own_positions[0].recommended.san == "g3"
    assert changed != before
    assert restored == before


def test_a_choice_applies_to_the_position_reached_by_another_move_order():
    explorer = Explorer()
    explorer.add("c4", e5=500, Nf6=500)
    explorer.add("c4 e5", Nc3=1000)
    explorer.add("c4 Nf6", Nc3=1000)
    explorer.add("c4 e5 Nc3", Nf6=1000)
    explorer.add("c4 Nf6 Nc3", e5=1000)
    explorer.add("c4 e5 Nc3 Nf6", g3=800, Nf3=200)
    explorer.name("c4 e5", "English Opening: King's English Variation")
    explorer.name("c4 Nf6", "English Opening: Anglo-Indian Defense")
    choices = chosen("c4 e5 Nc3 Nf6", "g1f3")

    repertoire = build(explorer, Engine(), ENGLISH, split_move=3, target_move=3, choices=choices)

    assert sorted(line_text(variant) for variant in repertoire.variants) == [
        "Nf6 Nc3 e5 Nf3",
        "e5 Nc3 Nf6 Nf3",
    ]
    assert [variant.own_positions[-1].chosen.san for variant in repertoire.variants] == ["Nf3"] * 2

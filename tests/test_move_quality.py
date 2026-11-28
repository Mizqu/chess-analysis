"""Move quality as the specification defines it (chapters 3 and 4.3).

Expected numbers are 1 / (1 + exp(-0.00368208 * cp)) worked out with decimal
arithmetic, independently of the code under test.
"""

import pytest
from chess import BLACK, WHITE
from chess.engine import Cp, Mate, MateGiven, PovScore

from chess_analysis.move_quality import (
    expected_score,
    has_only_one_move,
    is_mistake,
    move_loss,
)


def white_view(score) -> PovScore:
    """An evaluation from White's point of view; an int means centipawns."""
    return PovScore(Cp(score) if isinstance(score, int) else score, WHITE)


@pytest.mark.parametrize(
    ("cp", "expected"),
    [
        (0, 0.5),
        (1, 0.5009205190),
        (50, 0.5458964376),
        (100, 0.5910258972),
        (-100, 0.4089741028),
        (200, 0.6762116375),
        (-200, 0.3237883625),
        (300, 0.7511255009),
        (-300, 0.2488744991),
        (1000, 0.9754474363),
        (-1000, 0.0245525637),
    ],
)
def test_expected_score_of_the_side_that_the_evaluation_favours(cp, expected):
    assert expected_score(white_view(cp), WHITE) == pytest.approx(expected, abs=1e-9)


@pytest.mark.parametrize(
    ("score", "side", "expected"),
    [
        # The same evaluation, seen by the other side.
        (PovScore(Cp(100), WHITE), BLACK, 0.4089741028),
        (PovScore(Cp(-100), WHITE), BLACK, 0.5910258972),
        # An evaluation that carries Black's point of view.
        (PovScore(Cp(100), BLACK), BLACK, 0.5910258972),
        (PovScore(Cp(100), BLACK), WHITE, 0.4089741028),
    ],
)
def test_expected_score_follows_the_side_not_the_sign(score, side, expected):
    assert expected_score(score, side) == pytest.approx(expected, abs=1e-9)


@pytest.mark.parametrize(
    ("score", "white_expects", "black_expects"),
    [
        (Mate(1), 1.0, 0.0),
        (Mate(30), 1.0, 0.0),
        (Mate(-1), 0.0, 1.0),
        (Mate(-30), 0.0, 1.0),
        (MateGiven, 1.0, 0.0),
        (Mate(0), 0.0, 1.0),
    ],
)
def test_a_mate_is_certain(score, white_expects, black_expects):
    evaluation = white_view(score)

    assert expected_score(evaluation, WHITE) == white_expects
    assert expected_score(evaluation, BLACK) == black_expects


@pytest.mark.parametrize(
    ("best", "move", "side", "loss"),
    [
        (50, -100, WHITE, 0.1369223348),
        (35, 35, WHITE, 0.0),
        # Black: -100 for White is the better evaluation.
        (-100, 50, BLACK, 0.1369223348),
        (-100, -100, BLACK, 0.0),
        (Mate(3), 300, WHITE, 0.2488744991),
        (Mate(1), Mate(5), WHITE, 0.0),
        (0, Mate(-2), WHITE, 0.5),
        (Mate(-8), Mate(-1), WHITE, 0.0),
        (Mate(-3), -300, BLACK, 0.2488744991),
        (0, Mate(2), BLACK, 0.5),
    ],
)
def test_move_loss_is_the_drop_in_expected_score_of_the_mover(best, move, side, loss):
    assert move_loss(white_view(best), white_view(move), side) == pytest.approx(loss, abs=1e-9)


def judged_move(**change) -> bool:
    """A move exactly on every threshold of the starting configuration."""
    values = {
        "share": 0.03,
        "games": 100,
        "loss": 0.05,
        "min_share": 0.03,
        "min_games": 100,
        "min_loss": 0.05,
    }
    return is_mistake(**(values | change))


def test_a_move_on_every_threshold_is_a_mistake():
    assert judged_move() is True


@pytest.mark.parametrize(
    "change",
    [{"share": 0.0299}, {"games": 99}, {"loss": 0.0499}],
    ids=["rare", "few games", "small loss"],
)
def test_a_move_below_one_threshold_is_not_a_mistake(change):
    assert judged_move(**change) is False


@pytest.mark.parametrize(
    "change",
    [{"min_share": 0.04}, {"min_games": 101}, {"min_loss": 0.06}],
)
def test_the_thresholds_are_the_callers(change):
    assert judged_move(**change) is False


@pytest.mark.parametrize(
    ("replies", "side", "only_one"),
    [
        # The second reply loses 0.1820517945.
        ([100, -100], WHITE, True),
        # The second reply loses 0.0451294597.
        ([100, 50], WHITE, False),
        # Just under and just over 0.10: losses 0.0998952815 and 0.1007787318.
        ([0, -110], WHITE, False),
        ([0, -111], WHITE, True),
        ([-100, 100], BLACK, True),
        ([0, 111], BLACK, True),
        ([0, 110], BLACK, False),
        ([Mate(2), 500], WHITE, True),
        ([Mate(1), Mate(3)], WHITE, False),
        ([Mate(-2), -500], BLACK, True),
        # Only the second reply counts, however bad the third one is.
        ([0, -10, -900], WHITE, False),
    ],
)
def test_only_one_move_when_the_second_reply_loses_a_tenth(replies, side, only_one):
    assert has_only_one_move([white_view(score) for score in replies], side) is only_one


def test_a_single_legal_reply_is_the_only_move():
    assert has_only_one_move([white_view(-900)], WHITE) is True


def test_no_reply_is_not_an_only_move():
    assert has_only_one_move([], WHITE) is False

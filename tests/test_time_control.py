"""The increment of a time control as chess.com writes it (games specification 4.11)."""

import pytest

from chess_analysis.time_control import increment_per_move


@pytest.mark.parametrize(
    ("time_control", "increment"),
    [
        ("600", 0),
        ("600+5", 5),
        ("180+2", 2),
        ("60+0", 0),
        ("30+0.5", 0.5),
        # Daily games give days for a move, not an increment.
        ("1/86400", 0),
        ("1/259200", 0),
    ],
)
def test_the_increment_is_read_from_the_time_control(time_control, increment):
    assert increment_per_move(time_control) == increment


@pytest.mark.parametrize(
    "time_control",
    ["", "-", "abc", "600+", "+5", "600+5+1", "1/", "/86400", "1/86400+5", "-600", "600 +5"],
)
def test_a_time_control_that_cannot_be_read_has_no_increment(time_control):
    assert increment_per_move(time_control) is None

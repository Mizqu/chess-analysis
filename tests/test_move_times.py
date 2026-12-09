"""The seconds a player thought over each move (games specification 4.11).

The expected values are worked out by hand from: spent = the player's previous clock
- the clock after the move + the increment, never below 0, and 0 for a player's
first move.
"""

import pytest

from chess_analysis.game_analysis.move_times import spent_times

NO_CLOCK = None
UNREADABLE = None


def test_a_move_costs_the_difference_of_the_clocks_and_gets_the_increment_back():
    # 600+5. White: 600 -> 590 -> 585, Black: 600 -> 595. White's second move: 590-585+5.
    clocks = [590.0, 595.0, 585.0]
    assert spent_times(clocks, increment=5) == [0, 0, 10]


def test_a_time_control_without_an_increment_gives_the_difference():
    # White 590 then 575; Black 598 then 590. White's second move 15, Black's 8.
    clocks = [590.0, 598.0, 575.0, 590.0]
    assert spent_times(clocks, increment=0) == [0, 0, 15, 8]


def test_the_first_move_of_each_player_costs_nothing():
    assert spent_times([300.0, 299.0], increment=2) == [0, 0]


def test_the_clocks_of_the_two_players_do_not_mix():
    # White's moves 100 -> 90 -> 70, Black's 50 -> 49 -> 10: spent 0 0 | 20 | 39.
    clocks = [100.0, 50.0, 90.0, 49.0, 70.0, 10.0]
    assert spent_times(clocks, increment=0) == [0, 0, 10, 1, 20, 39]


def test_a_move_without_a_clock_has_no_time():
    assert spent_times([590.0, NO_CLOCK, 585.0], increment=5) == [0, None, 10]


def test_a_move_after_a_move_of_the_player_without_a_clock_has_no_time():
    # White's second move has no clock, so White's third has no previous clock.
    clocks = [590.0, 595.0, NO_CLOCK, 590.0, 570.0, 580.0]
    assert spent_times(clocks, increment=0) == [0, 0, None, 5, None, 10]


def test_a_game_without_clocks_has_no_times():
    assert spent_times([None, None, None], increment=5) == [None, None, None]


def test_an_unreadable_time_control_gives_no_time_where_the_increment_is_needed():
    # No guess of the increment: only the first moves, which need none, cost 0.
    clocks = [590.0, 595.0, 585.0, 590.0]
    assert spent_times(clocks, increment=UNREADABLE) == [0, 0, None, None]


def test_the_time_is_never_negative():
    # A clock that grew by more than the increment: 590 -> 600 with an increment of 5.
    clocks = [590.0, 595.0, 600.0]
    assert spent_times(clocks, increment=5) == [0, 0, 0]


def test_the_time_has_no_floating_point_noise():
    # 590.3 - 585.1 + 0 is 5.199999999999932 in floating point.
    clocks = [590.3, 600.0, 585.1]
    assert spent_times(clocks, increment=0) == [0, 0, 5.2]


def test_no_moves_have_no_times():
    assert spent_times([], increment=5) == []


@pytest.mark.parametrize("increment", [0, 5])
def test_there_is_one_time_for_each_move(increment):
    assert len(spent_times([1.0] * 7, increment=increment)) == 7

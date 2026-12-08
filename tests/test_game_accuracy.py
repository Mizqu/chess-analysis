"""The accuracy of a game from the evaluations of its positions (game accuracy
specification 4.1, 7 and 9).
"""

import chess
import pytest

from chess_analysis.game_accuracy import (
    game_accuracy,
    move_accuracies,
    move_accuracy,
    player_accuracy,
    win_percentage,
)
from chess_analysis.game_collection.analyses import (
    AnalysedMove,
    GameAnalysis,
    PositionEvaluation,
)
from chess_analysis.game_collection.games import Game, Player

# What a position says where the game ends by mate or stalemate.
ENDED = PositionEvaluation(cp=None, mate=None, best=None)
# The final positions, by what happened and who did it.
WHITE_MATES = "R6k/6pp/8/8/8/8/8/7K b - - 0 1"
BLACK_MATES = "7k/8/8/8/8/8/6PP/r6K w - - 0 1"
WHITE_STALEMATES = "7k/5Q2/6K1/8/8/8/8/8 b - - 0 1"
BLACK_STALEMATES = "8/8/8/8/8/6k1/5q2/7K w - - 0 1"


def cp(value: int) -> PositionEvaluation:
    return PositionEvaluation(cp=value, mate=None, best="a2a3")


def mate(moves: int) -> PositionEvaluation:
    return PositionEvaluation(cp=None, mate=moves, best="a2a3")


def final(fen: str):
    return lambda: chess.Board(fen)


def unasked() -> chess.Board:
    raise AssertionError("every position has an evaluation")


@pytest.mark.parametrize(
    ("centipawns", "expected"),
    [(0, 50), (100, 55.996), (-100, 44.004), (1000, 91.759), (1500, 91.759)],
)
def test_the_win_percentage_of_an_evaluation(centipawns, expected):
    assert win_percentage(centipawns) == pytest.approx(expected, abs=0.001)


@pytest.mark.parametrize(
    ("loss", "expected"), [(0, 100), (2, 78.036), (9, 32.759), (20, 8.374)]
)
def test_the_accuracy_of_a_move_falls_with_its_loss(loss, expected):
    assert move_accuracy(loss) == pytest.approx(expected, abs=0.001)


@pytest.mark.parametrize(
    ("moves", "expected", "tolerance"),
    [([100, 100, 0], 43.56, 0.005), ([100] * 19 + [0], 88.958, 0.001)],
)
def test_the_accuracy_of_a_player_is_a_power_mean_with_a_floor(moves, expected, tolerance):
    assert player_accuracy(moves) == pytest.approx(expected, abs=tolerance)


def test_a_player_is_between_the_floor_and_100():
    for number in range(1, 80):
        assert 5 <= player_accuracy([0] * number) == pytest.approx(5)
        assert 100 >= player_accuracy([100] * number) == pytest.approx(100)


@pytest.mark.parametrize(
    ("positions", "white", "black"),
    [
        # White gives up the game with the second move.
        ([cp(20), cp(20), cp(20), cp(-300), cp(-300)], 35.666, 100),
        # The same seen from Black's side: Black does so with the second move.
        ([cp(-20), cp(-20), cp(-20), cp(-20), cp(300)], 100, 35.666),
    ],
)
def test_each_side_is_judged_from_its_own_point_of_view(positions, white, black):
    accuracy = game_accuracy(positions, unasked)

    assert accuracy.white == pytest.approx(white, abs=0.001)
    assert accuracy.black == pytest.approx(black, abs=0.001)


def test_the_moves_of_both_sides_come_in_order():
    positions = [cp(20), cp(20), cp(20), cp(-300), cp(-300)]

    assert move_accuracies(positions, unasked) == pytest.approx(
        [100, 100, 10.047, 100], abs=0.001
    )


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (cp(1500), cp(1001)),
        (cp(-1200), cp(-2500)),
        (mate(3), mate(7)),
        (mate(-3), mate(-1)),
        (mate(2), cp(1200)),
        (cp(-1000), mate(-4)),
    ],
)
def test_mate_and_what_is_past_the_limit_count_as_the_limit(before, after):
    # One move of White and one of Black, both over the same two evaluations.
    assert move_accuracies([before, after, after], unasked) == [100, 100]


@pytest.mark.parametrize(
    ("positions", "side"),
    [
        # A mate for White turns into one for Black: the whole range, for White.
        ([mate(2), mate(-2)], "white"),
        # And the other way round, for Black.
        ([cp(0), mate(-2), mate(2)], "black"),
    ],
)
def test_a_mate_thrown_away_costs_the_whole_range(positions, side):
    # One move, so the side stands at the floor.
    assert getattr(game_accuracy(positions, unasked), side) == pytest.approx(5)
    # 91.759 - 8.241 points of win percentage.
    assert move_accuracies(positions, unasked)[-1] == pytest.approx(0.0032, abs=0.001)


@pytest.mark.parametrize("before", [mate(1), cp(1000), cp(2400)])
def test_the_mating_move_of_white_loses_nothing(before):
    assert move_accuracies([before, ENDED], final(WHITE_MATES)) == [100]


@pytest.mark.parametrize("before", [mate(-1), cp(-1000), cp(-2400)])
def test_the_mating_move_of_black_loses_nothing(before):
    positions = [before, before, ENDED]

    assert game_accuracy(positions, final(BLACK_MATES)).black == 100


@pytest.mark.parametrize(
    ("positions", "board"),
    [
        ([cp(500), ENDED], WHITE_STALEMATES),
        ([cp(-500), cp(-500), ENDED], BLACK_STALEMATES),
    ],
)
def test_a_stalemate_by_the_winning_side_gives_up_the_win(positions, board):
    assert move_accuracies(positions, final(board))[-1] == pytest.approx(3.54, abs=0.005)


def test_a_side_with_one_move_has_the_accuracy_of_that_move():
    assert game_accuracy([cp(20), cp(-300)], unasked).white == pytest.approx(10.047, abs=0.001)
    # Not below the floor.
    stalemated = game_accuracy([cp(500), ENDED], final(WHITE_STALEMATES))
    assert stalemated.white == pytest.approx(5)


@pytest.mark.parametrize(
    ("positions", "white"), [([cp(20), cp(20)], 100), ([cp(20)], None), ([], None)]
)
def test_a_side_without_a_move_has_no_accuracy(positions, white):
    accuracy = game_accuracy(positions, unasked)

    assert (accuracy.white, accuracy.black) == (white, None)


# Two games of 19 plies: White stalemates in one and mates in the other.
STALEMATE_MOVES = (
    "e3 a5 Qh5 Ra6 Qxa5 h5 h4 Rah6 Qxc7 f6 Qxd7+ Kf7 Qxb7 Qd3 Qxb8 Qh7 Qxc8 Kg6 Qe6"
)
MATE_MOVES = "Nf3 Nf6 Ng1 Ng8 " * 3 + "e4 e5 Bc4 Nc6 Qh5 Nf6 Qxf7#"


def analysed_game(moves: str, positions: list[PositionEvaluation]) -> Game:
    """A game of one uuid whose stored analysis has these moves and evaluations."""
    board = chess.Board()
    analysed = [
        AnalysedMove(uci=board.push_san(san).uci(), category="good", loss=0, clock=None)
        for san in moves.split()
    ]
    return Game(
        uuid="one-game",
        url="https://www.chess.com/game/live/1",
        end_time=0,
        time_class="blitz",
        time_control="180",
        rated=True,
        white=Player(username="a", rating=1000, result="win"),
        black=Player(username="b", rating=1000, result="resigned"),
        color="white",
        result="win",
        pgn=moves,
        analysis=GameAnalysis(state="ready", depth=16, moves=analysed, positions=positions),
    )


def test_a_game_that_was_listed_shows_the_accuracy_of_its_new_analysis():
    first = analysed_game("e4 e5 g4 Nc6", [cp(20), cp(20), cp(20), cp(-300), cp(-300)])
    # Analysed again: the same moves, and none of them loses anything now.
    again = analysed_game("e4 e5 g4 Nc6", [cp(20)] * 5)

    assert first.summary().accuracy.white == pytest.approx(35.666, abs=0.001)
    assert again.summary().accuracy.white == 100
    assert first.summary().accuracy.white == pytest.approx(35.666, abs=0.001)


def test_the_moves_tell_mate_from_stalemate_in_a_game_that_was_listed():
    positions = [cp(500)] * 19 + [ENDED]

    mated = analysed_game(MATE_MOVES, positions).summary().accuracy
    stalemated = analysed_game(STALEMATE_MOVES, positions).summary().accuracy

    assert mated.white == 100
    # Nine moves of 100 and the stalemating one, which counts as the floor.
    assert stalemated.white == pytest.approx(78.937, abs=0.001)

"""Which configured opening a game belongs to (games specification 4.9.3)."""

import pytest
from repertoire_fakes import CARO_KANN, ENGLISH, board_after

from chess_analysis.config import Opening
from chess_analysis.game_analysis.opening_assignment import assigned_opening

LONDON = Opening(id="london", name="Obrona przeciw Londonowi", moves=["d4", "d5", "Bf4"], color="black")
OPENINGS = [ENGLISH, CARO_KANN, LONDON]


def assigned(color: str, sans: str, openings=OPENINGS) -> str | None:
    return assigned_opening(openings, color, list(board_after(sans).move_stack))


@pytest.mark.parametrize(
    ("color", "moves", "opening"),
    [
        ("white", "c4 e5 Nc3", "english"),
        ("white", "c4", "english"),
        # The same moves with the other colour are the opponent's opening.
        ("black", "c4 e5 Nc3", None),
        ("black", "e4 c6 d4", "caro-kann"),
        ("white", "e4 c6 d4", None),
        ("black", "e4 e5", None),
        # The game is over before the moves of the opening are complete.
        ("black", "e4", None),
        ("white", "d4 c5 c4", None),
        # Reached by another order of moves: the first moves decide.
        ("white", "Nf3 Nf6 c4", None),
        # A new opening needs nothing but its entry in the configuration.
        ("black", "d4 d5 Bf4 Nf6", "london"),
    ],
)
def test_the_colour_and_the_first_moves_decide(color, moves, opening):
    assert assigned(color, moves) == opening


def test_of_two_openings_that_match_the_one_with_more_moves_wins():
    advance = Opening(id="advance", name="Zaawansowany", moves=["e4", "c6", "d4", "d5", "e5"], color="black")

    for openings in ([CARO_KANN, advance], [advance, CARO_KANN]):
        assert assigned("black", "e4 c6 d4 d5 e5 Bf5", openings) == "advance"
        assert assigned("black", "e4 c6 Nc3", openings) == "caro-kann"

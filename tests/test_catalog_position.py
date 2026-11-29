"""The catalog position of a variant (specification 4.14)."""

import pytest
from repertoire_fakes import CARO_KANN, ENGLISH, board_after
from repertoire_samples import repertoire, variant

from chess_analysis.catalog.position import catalog_position


@pytest.mark.parametrize(
    ("opening", "line", "position_move", "reached"),
    [
        # White's second move is followed by nothing of the position; Black's reply is.
        (ENGLISH, "e5 Nc3 Nf6 Nf3", 2, "c4 e5 Nc3"),
        (CARO_KANN, "d4 d5 e5 Bf5", 2, "e4 c6 d4 d5"),
        (ENGLISH, "e5 Nc3 Nf6 Nf3", 3, "c4 e5 Nc3 Nf6 Nf3"),
        (CARO_KANN, "d4 d5 e5 Bf5", 3, "e4 c6 d4 d5 e5 Bf5"),
        # A shorter line gives its last position, whoever moved last.
        (ENGLISH, "e5 Nc3 Nf6", 3, "c4 e5 Nc3 Nf6"),
        (CARO_KANN, "d4 d5 e5", 8, "e4 c6 d4 d5 e5"),
        (CARO_KANN, "", 8, "e4 c6"),
        # The opening moves are a part of the line.
        (CARO_KANN, "d4 d5", 1, "e4 c6"),
    ],
    ids=[
        "white",
        "black",
        "white, end of the line",
        "black, end of the line",
        "white, short line",
        "black, short line",
        "no moves after the opening",
        "within the opening moves",
    ],
)
def test_it_follows_the_user_s_move_of_that_number(opening, line, position_move, reached):
    built = repertoire(variant("main", line, opening=opening), opening=opening)

    position = catalog_position(built, built.variants[0], position_move)

    assert position.epd() == board_after(reached).epd()

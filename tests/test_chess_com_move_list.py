"""The decoding of chess.com's move list (finished game import specification 4.2, point 6)."""

import chess
import pytest
from game_page_samples import archive, moves_of, numbers, page

from chess_analysis.chess_com_move_list import UnreadableMoves, decode_move_list

PLAYED = [number for number in numbers() if archive(number)["rules"] == "chess"]


@pytest.mark.parametrize("number", PLAYED)
def test_a_move_list_decodes_to_the_moves_of_the_archive_record(number):
    assert decode_move_list(page(number)["moveList"]) == moves_of(archive(number)["pgn"])


def test_a_promotion_is_among_the_samples():
    assert any(
        move.promotion
        for number in PLAYED
        for move in decode_move_list(page(number)["moveList"])
    )


def test_an_empty_move_list_has_no_moves():
    assert decode_move_list("") == []


def test_a_castling_is_the_move_of_the_king_by_two_squares():
    # 1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 4. O-O: the king goes from e1 (4) to g1 (6).
    alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789!?{~}(^)[_]@#$"

    def encoded(*moves: str) -> str:
        return "".join(
            alphabet[chess.parse_square(square)] for move in moves for square in (move[:2], move[2:])
        )

    moves = decode_move_list(encoded("e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "f8c5", "e1g1"))

    assert moves[-1] == chess.Move.from_uci("e1g1")


@pytest.mark.parametrize(
    "move_list",
    [
        "a",  # an odd length
        "kAk",  # an odd length after a legal move
        "e" + "\u00e9",  # a character outside the alphabet
        "ab",  # not legal: the rook cannot move to b1
        "\u0105a",  # an unknown first character
    ],
)
def test_an_unreadable_move_list_is_refused(move_list):
    with pytest.raises(UnreadableMoves):
        decode_move_list(move_list)


def test_the_refusal_repeats_nothing_of_the_input():
    with pytest.raises(UnreadableMoves) as refused:
        decode_move_list("Zq9")

    assert "Zq9" not in str(refused.value)

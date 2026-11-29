"""The moves of a game, read from its PGN."""

import logging

import pytest
from repertoire_fakes import board_after

from chess_analysis.game_collection.moves import main_line_moves

HEADERS = '[Event "Live Chess"]\n[White "SomePlayer"]\n[Black "OtherPlayer"]\n\n'


@pytest.mark.parametrize(
    ("movetext", "line"),
    [
        # As chess.com records a game, with clocks.
        ("1. e4 {[%clk 0:02:59]} 1... c6 {[%clk 0:02:58]} 2. d4 1-0", "e4 c6 d4"),
        # Variations are not part of the game.
        ("1. e4 c6 (1... e5 2. Nf3) 2. d4 *", "e4 c6 d4"),
        # Castling comes out as the king's move of two files.
        ("1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 4. O-O *", "e4 e5 Nf3 Nc6 Bc4 Bc5 O-O"),
        ("0-1", ""),
    ],
)
def test_the_moves_of_the_main_line_are_read(movetext, line):
    assert main_line_moves(HEADERS + movetext) == tuple(board_after(line).move_stack)


def test_an_empty_record_has_no_moves():
    assert main_line_moves("") == ()


def test_an_unreadable_move_ends_the_line_without_naming_the_players(caplog):
    with caplog.at_level(logging.DEBUG):
        moves = main_line_moves(HEADERS + "1. e4 c6 2. Ke5 d5 3. d4 *")

    assert moves == tuple(board_after("e4 c6").move_stack)
    assert "Player" not in caplog.text

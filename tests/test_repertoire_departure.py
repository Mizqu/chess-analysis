"""Where a game leaves the repertoire (games specification 4.9.4)."""

import chess
import pytest
from repertoire_fakes import CARO_KANN, ENGLISH, board_after
from repertoire_samples import mistake, repertoire, variant

from chess_analysis.config import Opening
from chess_analysis.game_analysis.departure import find_departure
from chess_analysis.notation import NamedMove
from chess_analysis.repertoire.model import OwnPosition, Variant


def line(name: str, moves: str, *mistakes, opening: Opening = ENGLISH) -> Variant:
    """A variant that recommends to the user the moves that its main line plays.

    As a built repertoire does, it recommends a move also in a last position in
    which the user moves.
    """
    built = variant(name, moves, *mistakes, opening=opening)
    board = opening.position()
    color = chess.WHITE if opening.color == "white" else chess.BLACK
    own = []
    for ply, played in enumerate([*built.moves, None]):
        if board.turn == color:
            recommended = (
                NamedMove(played.uci, played.san)
                if played is not None
                else NamedMove(first_move(board).uci(), board.san(first_move(board)))
            )
            own.append(
                OwnPosition(
                    ply=ply,
                    recommended=recommended,
                    out_of_practice=False,
                    chosen=None,
                    loss=0.0,
                    warning=False,
                    candidates=(),
                )
            )
        if played is not None:
            board.push_uci(played.uci)
    return built.model_copy(update={"own_positions": tuple(own)})


def first_move(board: chess.Board) -> chess.Move:
    return min(board.legal_moves, key=chess.Move.uci)


def game(sans: str) -> list[chess.Move]:
    return list(board_after(sans).move_stack)


def chosen(after: str, move: str) -> dict[str, str]:
    board = board_after(after)
    return {board.epd(): board.parse_san(move).uci()}


def departure(
    sans: str, *variants: Variant, choices=None, best=None, opening: Opening = ENGLISH
):
    moves = game(sans)
    return find_departure(
        opening,
        repertoire(*variants, opening=opening),
        choices or {},
        moves,
        best or [None] * (len(moves) + 1),
    )


def sans(line_moves) -> list[str]:
    return [move.san for move in line_moves]


MAIN = "e5 Nc3 Nf6 g3 d5 cxd5"


def test_another_move_of_the_user_leaves_the_repertoire():
    found = departure("c4 e5 g3 Nf6", line("a", MAIN))

    assert found.kind == "own_move"
    # Two moves of the game stay in the repertoire: 1.c4 e5.
    assert (found.ply, found.move_number) == (2, 2)
    assert found.played.san == "g3"
    assert found.repertoire_move.san == "Nc3"
    assert found.repertoire_move.fen == board_after("c4 e5 Nc3").fen()
    assert (found.reply, found.reply_source) == ((), None)


def test_a_later_move_of_the_user_is_numbered_as_in_the_game():
    found = departure("c4 e5 Nc3 Nf6 e3", line("a", MAIN))

    assert (found.kind, found.ply, found.move_number) == ("own_move", 4, 3)
    assert (found.played.san, found.repertoire_move.san) == ("e3", "g3")


def test_the_user_s_choice_is_the_repertoire_move_before_a_rebuild():
    found = departure(
        "c4 e5 Nc3 Nf6", line("a", MAIN), choices=chosen("c4 e5", "Nf3")
    )

    assert (found.kind, found.ply) == ("own_move", 2)
    assert (found.played.san, found.repertoire_move.san) == ("Nc3", "Nf3")


def test_playing_the_chosen_move_stays_although_the_lines_do_not_follow_it_yet():
    found = departure(
        "c4 e5 Nf3 Nc6 d4", line("a", MAIN), choices=chosen("c4 e5", "Nf3")
    )

    # 2.Nf3 is followed; the position after it is not part of the repertoire.
    assert (found.kind, found.ply, found.move_number) == ("followed", 3, 2)


def test_a_mistake_of_the_opponent_comes_with_its_punishment():
    blunder = mistake("c4 e5 Nc3", "Qg5", "Nf3 Qf5", share=0.1, loss=0.2)

    found = departure(
        "c4 e5 Nc3 Qg5 g3",
        line("a", MAIN, blunder),
        best=[None, None, None, None, "g2g3", None],
    )

    assert (found.kind, found.ply, found.move_number) == ("opponent_move", 3, 2)
    assert found.played.san == "Qg5"
    assert found.repertoire_move is None
    assert found.reply_source == "punishment"
    assert sans(found.reply) == ["Nf3", "Qf5"]
    assert found.reply[-1].fen == board_after("c4 e5 Nc3 Qg5 Nf3 Qf5").fen()


def test_a_mistake_listed_by_another_variant_of_the_position_is_punished_too():
    blunder = mistake("c4 e5 Nc3", "Qg5", "Nf3", share=0.1, loss=0.2)

    found = departure(
        "c4 e5 Nc3 Qg5", line("a", MAIN), line("b", "e5 Nc3 Nc6", blunder)
    )

    assert (found.reply_source, sans(found.reply)) == ("punishment", ["Nf3"])


def test_a_mistake_of_another_position_is_not_this_one():
    # The same move, listed for the position two moves earlier.
    elsewhere = mistake("c4", "a6", "d4", share=0.1, loss=0.2)

    found = departure(
        "c4 e5 Nc3 a6",
        line("a", MAIN, elsewhere),
        best=[None, None, None, None, "d2d4"],
    )

    assert (found.reply_source, sans(found.reply)) == ("analysis", ["d4"])


def test_another_move_of_the_opponent_gets_the_best_reply_of_the_game_analysis():
    found = departure(
        "c4 e5 Nc3 a6 g3",
        line("a", MAIN),
        best=["c2c4", "e7e5", "b1c3", "g8f6", "g1f3", "b8c6"],
    )

    assert (found.kind, found.ply, found.move_number) == ("opponent_move", 3, 2)
    assert (found.reply_source, sans(found.reply)) == ("analysis", ["Nf3"])
    assert found.reply[0].fen == board_after("c4 e5 Nc3 a6 Nf3").fen()


def test_an_opponent_departure_without_an_analysis_has_no_reply():
    found = departure("c4 e5 Nc3 a6", line("a", MAIN))

    assert (found.kind, found.reply, found.reply_source) == ("opponent_move", (), None)


def test_an_opponent_move_into_another_line_is_a_transposition():
    # 1.c4 Nf6 2.Nc3 e5 reaches the position of 1.c4 e5 2.Nc3 Nf6.
    first = line("a", "e5 Nc3 Nf6 g3")
    second = line("b", "Nf6 Nc3 g6 e4")

    found = departure("c4 Nf6 Nc3 e5 g3 d5", first, second)

    assert (found.kind, found.ply, found.move_number) == ("followed", 5, 3)


def test_the_user_s_move_after_a_transposition_is_judged_too():
    first = line("a", "e5 Nc3 Nf6 g3")
    second = line("b", "Nf6 Nc3 g6 e4")

    found = departure("c4 Nf6 Nc3 e5 e3", first, second)

    assert (found.kind, found.played.san, found.repertoire_move.san) == (
        "own_move",
        "e3",
        "g3",
    )


def test_an_opponent_move_into_a_position_with_a_choice_stays_in_the_repertoire():
    found = departure(
        "c4 e5 Nc3 d6 d4", line("a", MAIN), choices=chosen("c4 e5 Nc3 d6", "d4")
    )

    assert (found.kind, found.ply, found.move_number) == ("followed", 5, 3)


def test_a_game_that_goes_past_the_end_of_its_line_followed_it():
    found = departure("c4 e5 Nc3 Nf6 g3 d5 cxd5 Nxd5 Bg2", line("a", MAIN))

    # The line ends with 4.cxd5.
    assert (found.kind, found.ply, found.move_number) == ("followed", 7, 4)
    assert (found.played, found.repertoire_move, found.reply) == (None, None, ())


def test_a_game_that_ends_inside_its_line_followed_it_to_its_last_move():
    found = departure("c4 e5 Nc3 Nf6", line("a", MAIN))

    assert (found.kind, found.ply, found.move_number) == ("followed", 4, 2)


def test_the_user_s_move_after_the_last_position_of_a_line_is_not_a_departure():
    # The line ends with 2...Nf6, and the user may play anything after it.
    found = departure("c4 e5 Nc3 Nf6 h4", line("a", "e5 Nc3 Nf6"))

    assert (found.kind, found.ply, found.move_number) == ("followed", 4, 2)


def test_a_choice_in_the_last_position_of_a_line_continues_it():
    found = departure(
        "c4 e5 Nc3 Nf6 h4",
        line("a", "e5 Nc3 Nf6"),
        choices=chosen("c4 e5 Nc3 Nf6", "g3"),
    )

    assert (found.kind, found.repertoire_move.san) == ("own_move", "g3")


def test_a_longer_line_through_the_last_position_of_a_shorter_one_continues_it():
    found = departure(
        "c4 e5 Nc3 Nf6 h4", line("a", "e5 Nc3 Nf6"), line("b", "e5 Nc3 Nf6 g3 d5")
    )

    assert (found.kind, found.repertoire_move.san) == ("own_move", "g3")


@pytest.mark.parametrize(
    ("moves", "kind", "ply", "number", "expected"),
    [
        ("e4 c6 d4 d5 e5 c5", "own_move", 5, 3, "Bf5"),
        ("e4 c6 Nc3 d5", "opponent_move", 2, 2, None),
        ("e4 c6 d4 d5 e5 Bf5 Nf3", "followed", 6, 3, None),
        ("e4 c6", "followed", 2, 1, None),
    ],
)
def test_the_departure_for_a_user_who_plays_black(moves, kind, ply, number, expected):
    found = departure(
        moves, line("a", "d4 d5 e5 Bf5", opening=CARO_KANN), opening=CARO_KANN
    )

    assert (found.kind, found.ply, found.move_number) == (kind, ply, number)
    assert (found.repertoire_move and found.repertoire_move.san) == expected


def test_an_opening_that_is_not_built_has_no_departure():
    moves = game("c4 e5")

    assert find_departure(ENGLISH, None, {}, moves, [None] * 3) is None


def test_a_repertoire_without_variants_has_no_departure():
    assert departure("c4 e5 Nc3") is None

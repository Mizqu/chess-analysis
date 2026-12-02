"""The record that a game's page makes (finished game import specification 4.2, 5.1).

The expected records are those of the monthly archive for the same games
(tests/data/chess_com_game_page).
"""

import copy

import pytest
from game_page_samples import archive, numbers, page, standard_user_games

from chess_analysis.chess_com import ChessComUnexpectedShape
from chess_analysis.game_analysis.game_moves import read_game
from chess_analysis.game_collection.game_page_import import (
    GameRefused,
    archive_record,
    canonical_url,
    game_number,
    read_page,
)

STANDARD = [number for number in numbers() if archive(number)["rules"] == "chess"]
CHESS960 = [number for number in numbers() if archive(number)["rules"] != "chess"]
# A long game of the user, with a castling and a promotion.
LONG_GAME = 900000000008
# A short one, of three plies.
SHORT_GAME = 900000000011


def record_of(number: int) -> dict:
    return archive_record(read_page(page(number)))


@pytest.mark.parametrize("number", STANDARD)
def test_a_page_makes_the_record_that_the_archive_has(number):
    made, expected = record_of(number), archive(number)

    assert {name: value for name, value in made.items() if name != "pgn"} == {
        name: value for name, value in expected.items() if name != "pgn"
    }


@pytest.mark.parametrize("number", STANDARD)
def test_the_moves_and_clocks_of_the_record_are_those_of_the_archive(number):
    made, expected = read_game(record_of(number)["pgn"]), read_game(archive(number)["pgn"])

    assert made.complete
    assert [played.move for played in made.moves] == [played.move for played in expected.moves]
    assert [played.clock for played in made.moves] == pytest.approx(
        [played.clock for played in expected.moves], abs=0.1
    )


@pytest.mark.parametrize("number", STANDARD)
def test_the_movetext_of_the_record_is_that_of_the_archive(number):
    def movetext(pgn: str) -> str:
        return pgn.strip().split("\n\n")[-1].replace("\n", " ")

    assert movetext(record_of(number)["pgn"]) == movetext(archive(number)["pgn"])


def test_the_samples_cover_every_result_code_of_the_collection():
    reasons = {
        result
        for number in standard_user_games()
        for result in (archive(number)["white"]["result"], archive(number)["black"]["result"])
    }

    assert reasons >= {
        "win",
        "resigned",
        "checkmated",
        "timeout",
        "abandoned",
        "agreed",
        "repetition",
        "stalemate",
        "insufficient",
    }


def test_the_record_has_the_headers_of_the_archive_but_the_opening_code():
    made = record_of(LONG_GAME)["pgn"]

    headers = [line for line in made.splitlines() if line.startswith("[")]
    expected = [line for line in archive(LONG_GAME)["pgn"].splitlines() if line.startswith("[")]
    shared = (
        "Event Site Date Round White Black Result WhiteElo BlackElo TimeControl Termination Link"
    ).split()
    assert [line for line in headers if line.split()[0][1:] in shared] == [
        line for line in expected if line.split()[0][1:] in shared
    ]
    assert not [line for line in headers if line.startswith("[ECO")]


def test_a_clock_without_a_tenth_has_none_written():
    assert "{[%clk 0:09:44]}" in archive(LONG_GAME)["pgn"]
    assert "{[%clk 0:09:44]}" in record_of(LONG_GAME)["pgn"]


def changed(number: int, **changes) -> dict:
    """The page of a game with some fields replaced."""
    return {**copy.deepcopy(page(number)), **changes}


@pytest.mark.parametrize(
    ("base", "increment", "time_class", "time_control"),
    [
        (60, 0, "bullet", "60"),
        (60, 1, "bullet", "60+1"),
        (180, 0, "blitz", "180"),
        (180, 2, "blitz", "180+2"),
        (300, 3, "blitz", "300+3"),
        (600, 0, "rapid", "600"),
        (600, 5, "rapid", "600+5"),
    ],
)
def test_the_time_class_follows_the_duration_of_the_game(
    base, increment, time_class, time_control
):
    control = {"baseMs": base * 1000} | ({"incrementMs": increment * 1000} if increment else {})

    made = archive_record(read_page(changed(LONG_GAME, timeControl=control)))

    assert (made["time_class"], made["time_control"]) == (time_class, time_control)


# One change to a valid game each; none of them is a game that can be stored.
UNREADABLE = {
    "an odd move list": {"moveList": "kAZ"},
    "a character that is no move": {"moveList": "ąą"},
    "an illegal move": {"moveList": "ab"},
    "another number of plies": {"plyCount": 4},
    "fewer clocks than plies": {"moveTimestamps": "6049,5906"},
    "a clock that is no number": {"moveTimestamps": "6049,x,6077,5735"},
    "an unknown reason": {"gameEndReason": "abducted"},
    "a fraction of a second": {"timeControl": {"baseMs": 600500}},
}


@pytest.mark.parametrize("change", UNREADABLE.values(), ids=UNREADABLE.keys())
def test_moves_that_cannot_be_read_are_refused(change):
    with pytest.raises(ChessComUnexpectedShape) as refused:
        archive_record(read_page(changed(SHORT_GAME, **change)))

    assert str(refused.value) == "Nie udało się odczytać ruchów partii z chess.com"


@pytest.mark.parametrize(
    "field", ["uuid", "moveList", "endTime", "timeControl", "pgnHeaders", "gameEndReason"]
)
def test_a_page_without_a_field_that_is_read_has_an_unexpected_shape(field):
    data = changed(SHORT_GAME)
    del data[field]

    with pytest.raises(ChessComUnexpectedShape):
        read_page(data)


def test_a_page_with_a_field_of_another_type_has_an_unexpected_shape():
    with pytest.raises(ChessComUnexpectedShape):
        read_page(changed(SHORT_GAME, plyCount="3"))


@pytest.mark.parametrize("number", CHESS960)
def test_other_rules_are_refused(number):
    with pytest.raises(GameRefused) as refused:
        read_page(page(number))

    assert refused.value.status == 422
    assert str(refused.value) == "Zbiór przyjmuje tylko standardowe szachy od zwykłej pozycji"


def test_other_rules_are_refused_even_for_a_page_of_another_shape():
    with pytest.raises(GameRefused):
        read_page({"type": "chess960", "typeName": "Chess960"})


def test_a_start_from_another_position_is_refused():
    start = "4k3/8/8/8/8/8/8/4K2R w K - 0 1"

    with pytest.raises(GameRefused) as refused:
        read_page(changed(SHORT_GAME, initialSetup=start))

    assert refused.value.status == 422


def test_the_usual_position_written_out_is_no_other_start():
    start = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"

    assert read_page(changed(SHORT_GAME, initialSetup=start)).id == SHORT_GAME


def test_a_start_that_is_no_position_has_an_unexpected_shape():
    with pytest.raises(ChessComUnexpectedShape) as refused:
        read_page(changed(SHORT_GAME, initialSetup="no position"))

    assert "no position" not in str(refused.value)


NUMBER = 900000000100


@pytest.mark.parametrize(
    ("address", "number"),
    [
        (f"https://www.chess.com/game/live/{NUMBER}", NUMBER),
        (f"https://www.chess.com/game/live/{NUMBER}/", NUMBER),
        (f"https://www.chess.com/game/live/{NUMBER}?username=x", NUMBER),
        (f"https://www.chess.com/game/live/{NUMBER}?tab=review#ply=10", NUMBER),
        (f"https://www.chess.com/game/live/{NUMBER}#ply=10", NUMBER),
        (f"https://www.chess.com/live/game/{NUMBER}", NUMBER),
        (f"https://www.chess.com/game/{NUMBER}", NUMBER),
        (f"https://www.chess.com/analysis/game/live/{NUMBER}", NUMBER),
        (f"https://www.chess.com/analysis/game/live/{NUMBER}/review", NUMBER),
        (f"https://www.chess.com/analysis/game/live/{NUMBER}/analysis?move=12", NUMBER),
        ("https://www.chess.com/game/live/1", 1),
        ("https://www.chess.com/game/live/" + "9" * 20, int("9" * 20)),
    ],
)
def test_the_pages_of_a_finished_game_are_addresses_of_it(address, number):
    assert game_number(address) == number


@pytest.mark.parametrize(
    "address",
    [
        "",
        f"http://www.chess.com/game/live/{NUMBER}",
        f"https://chess.com/game/live/{NUMBER}",
        f"https://www.chess.com.evil.example/game/live/{NUMBER}",
        f"https://evil.example/https://www.chess.com/game/live/{NUMBER}",
        f"https://www.chess.com/game/daily/{NUMBER}",
        f"https://www.chess.com/game/live/{NUMBER}/analysis",
        f"https://www.chess.com/game/live/{NUMBER}/review",
        f"https://www.chess.com/analysis/game/live/{NUMBER}/other",
        f"https://www.chess.com/live#g={NUMBER}",
        f"https://www.chess.com/analysis?gameId={NUMBER}",
        f"https://www.chess.com/game/live/0{NUMBER}",
        "https://www.chess.com/game/live/0",
        "https://www.chess.com/game/live/" + "9" * 21,
        f"https://www.chess.com/game/live/{NUMBER} ",
        f" https://www.chess.com/game/live/{NUMBER}",
        f"https://www.chess.com/game/live/{NUMBER}?x= y",
        "https://www.chess.com/game/live/12a",
        "https://www.chess.com/game/live/",
        "https://www.chess.com/game/live/１２３",
        f"https://www.chess.com/game/live/{NUMBER}\n",
    ],
)
def test_other_addresses_are_none(address):
    assert game_number(address) is None


def test_the_canonical_address_is_the_one_that_the_archive_writes():
    assert canonical_url(SHORT_GAME) == archive(SHORT_GAME)["url"]

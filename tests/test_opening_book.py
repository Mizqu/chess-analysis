"""Book moves along a path (specification 4.4.2).

The masters database is played by a stand-in transport: two positions answer with
responses captured from it, and a test describes the other positions it needs.
"""

import chess
import httpx
import pytest

from chess_analysis.config import load_config
from chess_analysis.explorer import Explorer
from chess_analysis.opening_book import BookStatus, OpeningBook

BOOK, OUT, UNKNOWN = BookStatus.BOOK, BookStatus.OUT_OF_BOOK, BookStatus.UNKNOWN
TOKEN = "not-a-real-token-of-the-tests"
# The path to the position of the `masters_castling` fixture.
BEFORE_CASTLING = "e4 c6 d4 d5 e5 Bf5 Nf3 e6 Be2 c5"


def path(line: str) -> list[chess.Move]:
    """The moves of a line in SAN from the initial position."""
    board = chess.Board()
    return [board.push_san(san) for san in line.split()]


def epd_after(line: str) -> str:
    board = chess.Board()
    for san in line.split():
        board.push_san(san)
    return board.epd()


class Masters:
    """The masters database: described positions; every other one has no games."""

    def __init__(self) -> None:
        self.bodies: dict[str, dict] = {}
        # The position of every request, in order.
        self.requests: list[str] = []
        # Returned or raised instead of the answer for a position.
        self.failures: dict[str, httpx.Response | Exception] = {}

    def add(self, line: str, **moves: int) -> None:
        """Describe the moves played after `line` and the number of games of each."""
        board = chess.Board()
        for san in line.split():
            board.push_san(san)
        counts = {"white": 0, "black": 0, "opening": None}
        described = [
            {**counts, "uci": board.parse_san(san).uci(), "draws": games}
            for san, games in moves.items()
        ]
        total = sum(moves.values())
        self.bodies[board.epd()] = {**counts, "draws": total, "moves": described}

    def follow(self, line: str) -> None:
        """Make every move of `line` one that the database knows well."""
        played: list[str] = []
        for san in line.split():
            self.add(" ".join(played), **{san: 1000})
            played.append(san)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/masters"
        position = chess.Board(request.url.params["fen"]).epd()
        self.requests.append(position)
        if (failure := self.failures.get(position)) is not None:
            if isinstance(failure, Exception):
                raise failure
            return failure
        empty = {"white": 0, "draws": 0, "black": 0, "opening": None, "moves": []}
        return httpx.Response(200, json=self.bodies.get(position, empty))


@pytest.fixture
def masters(explorer_fixture) -> Masters:
    database = Masters()
    for name in ("masters_start", "masters_castling"):
        captured = explorer_fixture(name)
        position = chess.Board(captured["request"]["params"]["fen"]).epd()
        database.bodies[position] = captured["body"]
    return database


@pytest.fixture
def make_book(config_data, write_config, masters):
    """An opening book on an explorer that talks to `masters`."""
    config_data["explorer"]["request_interval_seconds"] = 0.001
    made = []

    def make(min_games: int = 20, token: str | None = TOKEN) -> OpeningBook:
        config = load_config(write_config(config_data))
        explorer = Explorer(
            config.explorer, config.data_dir, token, transport=httpx.MockTransport(masters)
        )
        made.append(explorer)
        return OpeningBook(explorer, min_games)

    yield make
    for explorer in made:
        explorer.close()


# The threshold, on the captured numbers


@pytest.mark.parametrize(
    ("move", "min_games", "expected"),
    [
        # 1.e4: 1367488 games.
        ("e4", 20, BOOK),
        # 1.Na3: exactly 20 games.
        ("Na3", 20, BOOK),
        ("Na3", 21, OUT),
        # 1.f3: 12 games.
        ("f3", 20, OUT),
        ("f3", 12, BOOK),
    ],
)
def test_move_is_book_from_the_configured_number_of_games(move, min_games, expected, make_book):
    assert make_book(min_games).statuses(path(move)) == (expected,)


@pytest.mark.parametrize(
    ("move", "min_games", "expected"),
    [
        # The database writes castling as e1h1: 732 games.
        ("O-O", 732, BOOK),
        ("O-O", 733, OUT),
        # 6.c4: 45 games.
        ("c4", 45, BOOK),
        ("c4", 46, OUT),
        # 6.Nc3: 4 games.
        ("Nc3", 20, OUT),
        # Not among the moves of the database at all.
        ("h4", 1, OUT),
    ],
)
def test_every_move_of_a_path_is_asked_for(move, min_games, expected, make_book, masters):
    masters.follow(BEFORE_CASTLING)

    statuses = make_book(min_games).statuses(path(f"{BEFORE_CASTLING} {move}"))

    assert statuses == (BOOK,) * 10 + (expected,)
    assert len(masters.requests) == 11


def test_games_of_every_result_count(make_book, masters):
    masters.add("", e4=0)
    body = masters.bodies[chess.Board().epd()]
    body["moves"][0].update(white=7, draws=6, black=7)

    assert make_book(20).statuses(path("e4")) == (BOOK,)


def test_empty_path_has_no_statuses(make_book, masters):
    assert make_book().statuses([]) == ()
    assert masters.requests == []


# The book ends once


def test_no_move_after_the_first_unknown_one_is_book(make_book, masters):
    masters.add("", e4=1000)
    masters.add("e4", c6=1000)
    masters.add("e4 c6", a3=19, d4=1000)
    # Frequent, if anybody asked.
    masters.add("e4 c6 a3", d5=1000)

    statuses = make_book().statuses(path("e4 c6 a3 d5 d4"))

    assert statuses == (BOOK, BOOK, OUT, OUT, OUT)
    assert masters.requests == [epd_after(""), epd_after("e4"), epd_after("e4 c6")]


def test_return_to_a_known_position_does_not_reopen_the_book(make_book, masters):
    masters.add("Nf3", Nf6=1000)
    # Nobody takes the knight back; the initial position is reached again after 2...Ng8.
    masters.add("Nf3 Nf6", c4=1000)

    statuses = make_book().statuses(path("Nf3 Nf6 Ng1 Ng8 e4"))

    assert statuses == (BOOK, BOOK, OUT, OUT, OUT)
    assert len(masters.requests) == 3


def test_longer_path_asks_only_for_its_new_positions(make_book, masters):
    masters.follow("e4 c6 d4")
    book = make_book()

    assert book.statuses(path("e4 c6")) == (BOOK, BOOK)
    assert book.statuses(path("e4 c6 d4")) == (BOOK, BOOK, BOOK)
    assert len(masters.requests) == 3


def test_path_out_of_book_stays_out_without_further_requests(make_book, masters):
    book = make_book()
    assert book.statuses(path("f3")) == (OUT,)

    assert book.statuses(path("f3 e5 g4")) == (OUT, OUT, OUT)
    assert len(masters.requests) == 1


# The database is not available


@pytest.mark.parametrize(
    "failure",
    [
        httpx.ConnectError("no network"),
        httpx.ReadTimeout("timed out"),
        httpx.Response(401, text="refused"),
        httpx.Response(500, text="broken"),
        httpx.Response(200, text="<html>maintenance</html>"),
    ],
)
def test_unavailable_database_leaves_the_rest_of_the_path_unknown(failure, make_book, masters):
    masters.follow("e4 c6 d4 d5")
    masters.failures[epd_after("e4")] = failure

    statuses = make_book().statuses(path("e4 c6 d4 d5"))

    assert statuses == (BOOK, UNKNOWN, UNKNOWN, UNKNOWN)
    assert masters.requests == [epd_after(""), epd_after("e4")]


def test_missing_token_leaves_the_path_unknown(make_book, masters):
    assert make_book(token=None).statuses(path("e4 c6")) == (UNKNOWN, UNKNOWN)
    assert masters.requests == []


def test_failure_after_the_book_ended_changes_nothing(make_book, masters):
    masters.failures[epd_after("f3")] = httpx.ConnectError("no network")

    assert make_book().statuses(path("f3 e5")) == (OUT, OUT)


def test_cached_path_is_known_without_network(make_book, masters):
    masters.follow("e4 c6")
    make_book().statuses(path("e4 c6"))
    for line in ("", "e4"):
        masters.failures[epd_after(line)] = httpx.ConnectError("no network")

    assert make_book(token=None).statuses(path("e4 c6")) == (BOOK, BOOK)


def test_database_that_answers_again_is_used(make_book, masters):
    masters.follow("e4")
    masters.failures[epd_after("")] = httpx.ConnectError("no network")
    book = make_book()
    assert book.statuses(path("e4")) == (UNKNOWN,)

    del masters.failures[epd_after("")]

    assert book.statuses(path("e4")) == (BOOK,)

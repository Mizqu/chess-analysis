"""The PGN file of a repertoire (specification 4.9) and the route that downloads it."""

import io

import chess
import chess.pgn
import httpx
import pytest
from fastapi.testclient import TestClient
from repertoire_fakes import CARO_KANN, ENGLISH, Engine, Explorer, board_after, build

from chess_analysis.config import Opening, load_config
from chess_analysis.notation import LineMove, line_moves
from chess_analysis.pgn_export import repertoire_pgn
from chess_analysis.repertoire.model import Mistake, Repertoire, Variant
from chess_analysis.repertoire.storage import RepertoireStore
from chess_analysis.web.app import create_app

OWN_ADDRESS = "http://127.0.0.1:8765"
KINGS = "English Opening: King's English Variation"


def san_line(start: chess.Board, text: str) -> tuple[LineMove, ...]:
    """The moves written in SAN, played from `start`."""
    board = start.copy()
    return line_moves(start, [board.push_san(san) for san in text.split()])


def mistake(after: str, move: str, punishment: str, *, share: float, loss: float, opening=ENGLISH):
    """A mistake in the position reached by the SAN moves `after` from the initial position."""
    board = board_after(after)
    [played, *reply] = san_line(board, f"{move} {punishment}")
    return Mistake(
        ply=board.ply() - opening.position().ply(),
        move=played,
        share=share,
        games=500,
        loss=loss,
        only_move=False,
        punishment=tuple(reply),
    )


def variant(name: str, line: str, *mistakes: Mistake, opening=ENGLISH, **changes) -> Variant:
    fields = {
        "id": name,
        "name": name,
        "share": 0.5,
        "low_data": False,
        "moves": san_line(opening.position(), line),
        "own_positions": (),
        "mistakes": mistakes,
    }
    return Variant(**(fields | changes))


def repertoire(*variants: Variant, opening: Opening = ENGLISH) -> Repertoire:
    start = opening.position()
    return Repertoire(
        opening_id=opening.id,
        color=opening.color,
        opening_moves=line_moves(start.root(), start.move_stack),
        start_fen=start.fen(),
        requested_variants=5,
        coverage=1.0,
        variants=variants,
    )


def read_games(text: str) -> list[chess.pgn.Game]:
    """Every game of a PGN file, each read without errors."""
    file = io.StringIO(text)
    games = []
    while (game := chess.pgn.read_game(file)) is not None:
        assert game.errors == []
        games.append(game)
    return games


def sans(moves) -> list[str]:
    return [move.san for move in moves]


def sans_after(node: chess.pgn.GameNode) -> list[str]:
    """The main line that follows `node`, in SAN."""
    board = node.board()
    return [board.san_and_push(move) for move in node.mainline_moves()]


# Written by hand from specification 4.9.
ENGLISH_PGN = """\
[Event "Partia angielska - English Opening: King's English Variation"]
[Site "?"]
[Date "????.??.??"]
[Round "?"]
[White "?"]
[Black "?"]
[Result "*"]

1. c4 e5 ( 1... g5 { Błąd przeciwnika: udział 3%, strata 0,20. } 2. d4 ) ( 1...
f6 { Błąd przeciwnika: udział 4%, strata 0,12. } 2. d4 e6 ) 2. Nc3 Nf6
{ Pozycja docelowa. } ( 2... Nf6
{ Błąd przeciwnika (ruch z linii głównej): udział 35%, strata 0,06. } 3. g3 d5
) *

[Event "Partia angielska - English Opening: Symmetrical Variation"]
[Site "?"]
[Date "????.??.??"]
[Round "?"]
[White "?"]
[Black "?"]
[Result "*"]

1. c4 c5 2. Nc3 { Pozycja docelowa (mało danych). } *
"""

# The line ends with the opponent to move: its mistakes there follow the repeated last move.
CARO_KANN_PGN = """\
[Event "Obrona Caro-Kann - Caro-Kann Defense: Advance Variation"]
[Site "?"]
[Date "????.??.??"]
[Round "?"]
[White "?"]
[Black "?"]
[Result "*"]

1. e4 c6 2. d4 ( 2. Qh5 { Błąd przeciwnika: udział 4%, strata 0,30. } 2... d5 )
2... d5 { Pozycja docelowa. } ( 2... d5 3. f3
{ Błąd przeciwnika: udział 8%, strata 0,09. } 3... dxe4 4. fxe4 e5 ) ( 2... d5
3. Nd2 { Błąd przeciwnika: udział 5%, strata 0,06. } 3... dxe4 ) *
"""


def test_each_variant_is_a_game_with_its_main_line_and_the_mistakes_as_variations():
    built = repertoire(
        variant(
            KINGS,
            "e5 Nc3 Nf6",
            mistake("c4", "g5", "d4", share=0.031, loss=0.2),
            mistake("c4 e5 Nc3", "Nf6", "g3 d5", share=0.35, loss=0.06),
            mistake("c4", "f6", "d4 e6", share=0.04, loss=0.12),
        ),
        variant("English Opening: Symmetrical Variation", "c5 Nc3", low_data=True),
    )

    exported = repertoire_pgn(built, ENGLISH.name)

    assert exported == ENGLISH_PGN


def test_mistakes_in_the_target_position_leave_the_main_line_as_it_is():
    mistakes = [
        mistake("e4 c6", "Qh5", "d5", share=0.04, loss=0.3, opening=CARO_KANN),
        mistake("e4 c6 d4 d5", "f3", "dxe4 fxe4 e5", share=0.08, loss=0.09, opening=CARO_KANN),
        mistake("e4 c6 d4 d5", "Nd2", "dxe4", share=0.05, loss=0.06, opening=CARO_KANN),
    ]
    built = repertoire(
        variant("Caro-Kann Defense: Advance Variation", "d4 d5", *mistakes, opening=CARO_KANN),
        opening=CARO_KANN,
    )

    exported = repertoire_pgn(built, CARO_KANN.name)

    assert exported == CARO_KANN_PGN
    [game] = read_games(exported)
    assert sans_after(game) == ["e4", "c6", "d4", "d5"]


def test_a_mistake_is_read_back_in_the_position_in_which_it_can_be_played():
    built = repertoire(
        variant(KINGS, "e5 Nc3 Nf6", mistake("c4 e5 Nc3", "Nf6", "g3 d5", share=0.35, loss=0.06))
    )

    [game] = read_games(repertoire_pgn(built, ENGLISH.name))

    before = game.next().next().next()
    played, repeated = before.variations
    assert played.move == repeated.move == chess.Move.from_uci("g8f6")
    assert sans_after(game) == ["c4", "e5", "Nc3", "Nf6"]
    assert repeated.comment.startswith("Błąd przeciwnika")
    assert sans_after(repeated) == ["g3", "d5"]


def test_the_explanation_ends_the_main_line_as_a_marked_comment():
    explanation = "Struktura pionów: łańcuch c4–d3.\n\nPlan: zagraj b4, potem Gg2 źle nie stoi."
    built = repertoire(variant(KINGS, "e5 Nc3", explanation=explanation))

    [game] = read_games(repertoire_pgn(built, ENGLISH.name))

    assert game.end().comment == f"Pozycja docelowa.\n\nWyjaśnienie Claude'a:\n{explanation}"


@pytest.mark.parametrize(
    ("written", "read"),
    [
        ("Plan {b4} i dalej", "Plan (b4) i dalej"),
        ("Zamykający } nawias", "Zamykający ) nawias"),
        ("Otwierający { nawias", "Otwierający ( nawias"),
        ('{ } ( 1. d4 ) [Event "x"] *', '( ) ( 1. d4 ) [Event "x"] *'),
    ],
)
def test_braces_in_a_comment_do_not_end_it(written, read):
    built = repertoire(
        variant(KINGS, "e5 Nc3", explanation=written),
        variant("English Opening: Symmetrical Variation", "c5 Nc3"),
    )

    first, second = read_games(repertoire_pgn(built, ENGLISH.name))

    assert first.end().comment.endswith(f"Wyjaśnienie Claude'a:\n{read}")
    assert sans_after(first) == ["c4", "e5", "Nc3"]
    assert sans_after(second) == ["c4", "c5", "Nc3"]


@pytest.mark.parametrize("explanation", [None, ""])
def test_a_variant_without_an_explanation_has_only_the_target_comment(explanation):
    built = repertoire(variant(KINGS, "e5 Nc3", explanation=explanation))

    [game] = read_games(repertoire_pgn(built, ENGLISH.name))

    assert game.end().comment == "Pozycja docelowa."


def test_a_built_repertoire_with_mistakes_is_read_without_errors():
    explorer, engine = Explorer(), Engine()
    explorer.add("c4", e5=600, c5=400)
    explorer.add("c4 e5", g3=1000)
    explorer.add("c4 e5 g3", Nc6=800, d5=200)
    engine.rate("c4", c5=-100)
    engine.rate("c4 e5 g3", d5=-100)
    built = build(explorer, engine, target_move=4)

    games = read_games(repertoire_pgn(built, ENGLISH.name))

    assert len(games) == len(built.variants) == 2
    for game, expected in zip(games, built.variants, strict=True):
        assert game.headers["Event"] == f"Partia angielska - {expected.name}"
        assert game.headers["Result"] == "*"
        assert sans_after(game) == sans([*built.opening_moves, *expected.moves])
        assert expected.mistakes
        for found in expected.mistakes:
            position = [*game.mainline()][len(built.opening_moves) + found.ply - 1]
            line = [found.move, *found.punishment]
            assert sans(line) in [
                [position.board().san(branch.move), *sans_after(branch)]
                for branch in position.variations
            ]


@pytest.fixture
def client(config_data, write_config):
    """The application without a network, on the data directory of the test."""

    def offline(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"the export asked the network: {request.url}")

    app = create_app(
        load_config(write_config(config_data)), explorer_transport=httpx.MockTransport(offline)
    )
    with TestClient(app, base_url=OWN_ADDRESS) as client:
        yield client


@pytest.mark.parametrize(("opening", "line"), [(ENGLISH, "e5 Nc3"), (CARO_KANN, "d4 d5")])
def test_the_repertoire_of_an_opening_is_downloaded_as_one_file(
    client, config_data, tmp_path, opening, line
):
    built = repertoire(
        variant("First", line, explanation="Źródło siły: pole d5.", opening=opening),
        variant("Second", line, opening=opening),
        opening=opening,
    )
    RepertoireStore(tmp_path / "data").save(built)

    response = client.get(f"/api/openings/{opening.id}/pgn")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/x-chess-pgn; charset=utf-8"
    assert response.headers["content-disposition"] == f'attachment; filename="{opening.id}.pgn"'
    text = response.content.decode("utf-8")
    assert [game.headers["Event"] for game in read_games(text)] == [
        f"{opening.name} - First",
        f"{opening.name} - Second",
    ]
    assert "Źródło siły: pole d5." in text


@pytest.mark.parametrize(("opening_id", "reason"), [("english", "zbudowany"), ("french", "french")])
def test_there_is_no_file_without_a_repertoire(client, opening_id, reason):
    response = client.get(f"/api/openings/{opening_id}/pgn")

    assert response.status_code == 404
    assert reason in response.json()["detail"]

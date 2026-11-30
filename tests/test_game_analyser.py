"""What the analysis of one game finds (games specification 4.9)."""

import chess
import pytest
from analysis_fakes import BothDatabases, GameEngine
from chess.engine import Mate
from chess_com_substitute import USERNAME, archive_game
from repertoire_fakes import board_after

from chess_analysis.config import load_config
from chess_analysis.engine import Abandonment, AnalysisAbandoned
from chess_analysis.game_analysis.analyser import GameAnalyser
from chess_analysis.game_analysis.game_moves import UnreadableGame
from chess_analysis.game_collection.games import select_games
from chess_analysis.move_classification import Category

# Black's third move allows the mate.
MATE = (
    "1. e4 {[%clk 0:02:59.9]} 1... e5 {[%clk 0:02:58]} 2. Qh5 {[%clk 0:02:50.1]} "
    "2... Nc6 {[%clk 0:02:40]} 3. Bc4 {[%clk 0:02:30]} 3... Nf6 {[%clk 0:02:20.5]} "
    "4. Qxf7# {[%clk 0:02:10]} 1-0"
)
BEFORE_THE_BLUNDER = "e4 e5 Qh5 Nc6 Bc4"
PLIES = 7


def game(pgn: str = MATE, *, color: str = "white", opening_id: str | None = None):
    entry = archive_game(1, color=color)
    entry["pgn"] = pgn
    [collected] = select_games([entry], USERNAME).games
    return collected.model_copy(update={"opening_id": opening_id})


@pytest.fixture
def engine() -> GameEngine:
    engine = GameEngine()
    engine.rate("e4 e5 Qh5", Nc6=10)
    engine.rate(BEFORE_THE_BLUNDER, g6=0, Nf6=Mate(-1))
    engine.rate(f"{BEFORE_THE_BLUNDER} Nf6", Qxf7=Mate(1))
    return engine


@pytest.fixture
def explorer(engine) -> BothDatabases:
    explorer = BothDatabases(engine.asked)
    explorer.masters.add("", e4=5000)
    explorer.masters.add("e4", e5=20)
    # One master game fewer than a book move needs.
    explorer.masters.add("e4 e5", Qh5=19)
    return explorer


@pytest.fixture
def analyser(config_data, write_config, engine, explorer) -> GameAnalyser:
    config = load_config(write_config(config_data))
    return GameAnalyser(
        engine,
        explorer,
        config.openings,
        config.classification,
        config.repertoire,
        depth=config.games.analysis_depth,
    )


def analyse(analyser, found_game, progress=None):
    report = (lambda done, total: None) if progress is None else progress
    return analyser.analyse(found_game, Abandonment(), report)


def test_every_move_of_both_sides_gets_its_category_and_loss(analyser):
    analysis = analyse(analyser, game()).analysis

    assert analysis.state == "ready"
    assert [move.uci for move in analysis.moves] == [
        move.uci() for move in board_after("e4 e5 Qh5 Nc6 Bc4 Nf6 Qxf7#").move_stack
    ]
    assert [move.category for move in analysis.moves] == [
        Category.BOOK,
        Category.BOOK,
        # Out of the book, and level with every other move: the first in the alphabet is
        # the engine's best, and this one loses nothing.
        Category.EXCELLENT,
        Category.BEST,
        Category.EXCELLENT,
        Category.BLUNDER,
        Category.BEST,
    ]
    blunder = analysis.moves[5]
    # From a level position to a lost one.
    assert blunder.loss == pytest.approx(0.5)
    assert [move.loss for move in analysis.moves[:2]] == [0, 0]
    assert analysis.book_unknown is False
    # Of the rules that gave the categories (position games specification 4.9).
    assert analysis.categories_version == 2


def test_a_chance_that_the_opponent_s_mistake_gave_and_the_move_missed(analyser, engine):
    missed = MATE.replace("4. Qxf7# {[%clk 0:02:10]} 1-0", "4. d3 *")
    engine.rate(f"{BEFORE_THE_BLUNDER} Nf6", d3=0)

    analysis = analyse(analyser, game(missed)).analysis

    assert analysis.moves[6].category is Category.MISS


def test_every_move_has_the_clock_of_its_mover(analyser):
    analysis = analyse(analyser, game()).analysis

    assert [move.clock for move in analysis.moves] == [
        179.9,
        178.0,
        170.1,
        160.0,
        150.0,
        140.5,
        130.0,
    ]


def test_a_game_without_clock_times_has_none(analyser):
    analysis = analyse(analyser, game("1. e4 e5 *")).analysis

    assert [move.clock for move in analysis.moves] == [None, None]


def test_every_position_is_evaluated_from_white_s_point_of_view(analyser):
    positions = analyse(analyser, game()).analysis.positions

    assert len(positions) == PLIES + 1
    assert (positions[3].cp, positions[3].mate, positions[3].best) == (-10, None, "b8c6")
    assert (positions[6].cp, positions[6].mate, positions[6].best) == (None, 1, "h5f7")
    # The game ends there by mate.
    assert (positions[7].cp, positions[7].mate, positions[7].best) == (None, None, None)


def test_each_position_is_analysed_once_with_one_line_and_yields_to_other_work(
    analyser, engine
):
    reported = []

    analysis = analyse(analyser, game(), lambda done, total: reported.append((done, total)))

    board = chess.Board()
    positions = [board.epd()]
    for move in board_after("e4 e5 Qh5 Nc6 Bc4 Nf6 Qxf7#").move_stack:
        board.push(move)
        positions.append(board.epd())
    # The mated position has no legal move, and no line.
    assert engine.analyses == [(position, 16, 1) for position in positions[:-1]] + [
        (positions[-1], 16, 0)
    ]
    assert engine.deferrable == [True] * (PLIES + 1)
    assert analysis.analysis.depth == 16
    assert reported == [(done, PLIES + 1) for done in range(1, PLIES + 2)]


def test_the_explorer_is_asked_only_between_builds(analyser, engine):
    analyse(analyser, game("1. c4 e5 *", opening_id="english"))

    questions = [what for what in engine.asked if what != "analysis"]
    assert "players" in questions and "masters" in questions
    assert all(
        questions[index - 1] == "wait"
        for index, what in enumerate(questions)
        if what != "wait"
    )


def test_the_masters_database_is_not_asked_after_the_book_ends(analyser, explorer):
    analyse(analyser, game())

    # Up to the third move of the game, the first one outside the book.
    assert len(explorer.masters.requests) == 3


def test_a_game_analysed_without_the_theory_is_marked(analyser, explorer):
    explorer.offline = True

    result = analyse(analyser, game("1. c4 e5 *", opening_id="english"))

    assert result.analysis.state == "ready"
    assert result.analysis.book_unknown is True
    assert Category.BOOK not in [move.category for move in result.analysis.moves]
    assert result.variant_key is None


def test_a_game_of_an_opening_gets_its_variant_key(analyser, explorer):
    explorer.name("c4", "English Opening")
    explorer.add("c4", e5=1000)
    explorer.name("c4 e5", "English Opening: King's English, Main")

    result = analyse(analyser, game("1. c4 e5 *", opening_id="english"))

    assert result.variant_key == "English Opening: King's English"


@pytest.mark.parametrize("opening_id", [None, "french"])
def test_a_game_of_no_configured_opening_has_no_variant_key(analyser, explorer, opening_id):
    result = analyse(analyser, game(opening_id=opening_id))

    assert result.variant_key is None
    assert explorer.requests == []


@pytest.mark.parametrize("pgn", ["*", "1. e4 *"])
def test_a_game_of_at_most_one_move_is_not_analysed(analyser, engine, pgn):
    result = analyse(analyser, game(pgn, opening_id="english"))

    assert result.analysis.state == "skipped"
    assert (result.analysis.moves, result.analysis.positions) == ((), ())
    assert result.variant_key is None
    assert engine.asked == []


@pytest.mark.parametrize("pgn", ["1. e4 e5 2. Ke3 *", "1. e5 *"])
def test_a_record_with_an_illegal_move_is_unreadable(analyser, engine, caplog, pgn):
    with pytest.raises(UnreadableGame):
        analyse(analyser, game(f'[White "somebody-else"]\n\n{pgn}'))

    assert engine.asked == []
    # The record names the players, which no log may.
    assert "somebody-else" not in caplog.text


def test_an_abandoned_analysis_ends(analyser):
    abandonment = Abandonment()
    abandonment.abandon()

    with pytest.raises(AnalysisAbandoned):
        analyser.analyse(game(), abandonment, lambda done, total: None)

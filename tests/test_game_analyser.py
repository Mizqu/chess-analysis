"""What the analysis of one game finds (games specification 4.9)."""

import threading
import time

import chess
import pytest
from analysis_fakes import BothDatabases, GameEngine
from chess.engine import Cp, Mate, PovScore
from chess_com_substitute import USERNAME, archive_game
from repertoire_fakes import board_after

from chess_analysis.config import load_config
from chess_analysis.engine import Abandonment, AnalysisAbandoned, Engine, EngineError
from chess_analysis.game_analysis.analyser import GameAnalyser
from chess_analysis.game_analysis.game_moves import UnreadableGame
from chess_analysis.game_collection.games import select_games
from chess_analysis.move_classification import Category
from chess_analysis.move_quality import expected_score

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
        # The only mate: every other move leaves a level position.
        Category.GREAT,
    ]
    blunder = analysis.moves[5]
    # From a level position to a lost one.
    assert blunder.loss == pytest.approx(0.5)
    assert [move.loss for move in analysis.moves[:2]] == [0, 0]
    assert analysis.book_unknown is False
    # Of the rules that gave the categories (position games specification 4.9).
    assert analysis.categories_version == 3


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


def positions_of(line: str) -> list[str]:
    """Every position of the game `line`, from the initial one."""
    board = chess.Board()
    positions = [board.epd()]
    for move in board_after(line).move_stack:
        board.push(move)
        positions.append(board.epd())
    return positions


def test_each_position_is_analysed_once_with_one_line_and_yields_to_other_work(
    analyser, engine
):
    reported = []

    analysis = analyse(analyser, game(), lambda done, total: reported.append((done, total)))

    positions = positions_of("e4 e5 Qh5 Nc6 Bc4 Nf6 Qxf7#")
    # The mated position has no legal move, and no line.
    assert [asked for asked in engine.analyses if asked[2] != 2] == [
        (position, 16, 1) for position in positions[:-1]
    ] + [(positions[-1], 16, 0)]
    assert engine.deferrable == [True] * len(engine.analyses)
    assert analysis.analysis.depth == 16
    assert reported == [(done, PLIES + 1) for done in range(1, PLIES + 2)]


def test_a_second_line_is_asked_for_only_where_it_can_change_the_category(analyser, engine):
    reported = []

    analyse(analyser, game(), lambda done, total: reported.append(len(engine.analyses)))

    positions = positions_of("e4 e5 Qh5 Nc6 Bc4 Nf6 Qxf7#")
    # 2... Nc6 and 4. Qxf7# are the engine's moves out of the book. Each gets its
    # second line, as deep as the first, once the position after it is analysed.
    expected = [(position, 16, 1) for position in positions[:-1]] + [(positions[-1], 16, 0)]
    expected.insert(5, (positions[3], 16, 2))
    expected.append((positions[6], 16, 2))
    assert engine.analyses == expected
    # The progress of a position counts it once its move needs nothing more.
    assert reported == [1, 2, 3, 4, 6, 7, 8, 10]


def test_a_book_move_gets_no_second_line_although_it_is_the_engine_s(analyser, engine):
    engine.rate("", e4=30)

    analysis = analyse(analyser, game("1. e4 e5 *")).analysis

    assert [move.category for move in analysis.moves] == [Category.BOOK, Category.BOOK]
    assert [lines for _, _, lines in engine.analyses] == [1, 1, 1]


# 5. Nxe5 leaves the queen to the bishop on g4.
LEGAL = "1. e4 e5 2. Nf3 d6 3. Bc4 Bg4 4. Nc3 g6 5. Nxe5 *"


@pytest.mark.parametrize(
    ("scores", "category"),
    [
        pytest.param({"Nxe5": 50}, Category.BRILLIANT, id="a level alternative"),
        # The second best move wins as well, so the sacrifice was not needed.
        pytest.param({"Nxe5": 900, "h3": 800}, Category.BEST, id="a winning alternative"),
    ],
)
def test_a_sacrifice_of_the_engine_s_move_is_brilliant_by_its_second_line(
    analyser, engine, scores, category
):
    engine.rate("e4 e5 Nf3 d6 Bc4 Bg4 Nc3 g6", **scores)
    # The evaluation after the move, from Black's point of view: that before it.
    engine.rate("e4 e5 Nf3 d6 Bc4 Bg4 Nc3 g6 Nxe5", Bxd1=-scores["Nxe5"])

    analysis = analyse(analyser, game(LEGAL)).analysis

    assert analysis.moves[-1].category is category
    before = positions_of("e4 e5 Nf3 d6 Bc4 Bg4 Nc3 g6 Nxe5")[-2]
    assert (before, 16, 2) in engine.analyses


@pytest.mark.parametrize(
    ("stored", "depth"),
    [
        pytest.param(11, 16, id="shallower than configured"),
        pytest.param(16, 16, id="as configured"),
        # A smaller configured depth takes nothing from an analysis.
        pytest.param(18, 18, id="deeper than configured"),
    ],
)
def test_a_recalculation_is_as_deep_as_configured_and_never_less_deep_than_before(
    analyser, engine, stored, depth
):
    analysed = analyse(analyser, game()).analysis
    engine.analyses.clear()
    ready = game().model_copy(update={"analysis": analysed.model_copy(update={"depth": stored})})

    recalculated = analyser.recalculate(ready, Abandonment())

    assert recalculated.depth == depth
    assert {asked for _, asked, _ in engine.analyses} == {depth}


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


class ParallelEngine(GameEngine):
    """The engine with `processes` processes: each analysis takes its time, and the
    positions of the game end in another order than they start.
    """

    def __init__(self, processes: int) -> None:
        super().__init__()
        self.processes = processes
        self._lock = threading.Lock()
        self.running = 0
        self.most_at_once = 0
        # Positions whose analysis fails, and positions whose analysis never ends by itself.
        self.failing: set[str] = set()
        self.hanging: set[str] = set()
        self.hung = threading.Semaphore(0)
        self.ended_abandoned = 0

    def analyse(self, board, depth, lines, abandonment=None, *, deferrable=False):
        with self._lock:
            self.running += 1
            self.most_at_once = max(self.most_at_once, self.running)
        try:
            if board.epd() in self.failing:
                # Fails while the hanging search runs on the other process.
                assert self.hung.acquire(timeout=10)
                raise EngineError("Silnik przerwał analizę.")
            if board.epd() in self.hanging:
                self.hung.release()
                while True:
                    time.sleep(0.01)
                    abandonment.check()
            time.sleep((len(board.move_stack) % 3) * 0.02)
            return super().analyse(board, depth, lines, abandonment, deferrable=deferrable)
        except AnalysisAbandoned:
            with self._lock:
                self.ended_abandoned += 1
            raise
        finally:
            with self._lock:
                self.running -= 1


def parallel_analyser(config_data, write_config, explorer, processes) -> tuple:
    engine = ParallelEngine(processes)
    engine.rate("e4 e5 Qh5", Nc6=10)
    engine.rate(BEFORE_THE_BLUNDER, g6=0, Nf6=Mate(-1))
    engine.rate(f"{BEFORE_THE_BLUNDER} Nf6", Qxf7=Mate(1))
    config = load_config(write_config(config_data))
    return engine, GameAnalyser(
        engine,
        explorer,
        config.openings,
        config.classification,
        config.repertoire,
        depth=config.games.analysis_depth,
    )


def test_two_processes_analyse_the_game_on_both_with_the_result_of_one(
    config_data, write_config, explorer
):
    results = {}
    for processes in (1, 2, 3):
        engine, analyser = parallel_analyser(config_data, write_config, explorer, processes)
        reported = []

        results[processes] = analyse(
            analyser, game(), lambda done, total: reported.append((done, total))
        )

        assert reported == [(done, PLIES + 1) for done in range(1, PLIES + 2)]
        assert engine.most_at_once == processes
    assert results[2] == results[1]
    assert results[3] == results[1]
    assert results[1].analysis.moves[5].category is Category.BLUNDER


def test_one_process_asks_for_the_positions_in_the_order_of_the_game(
    config_data, write_config, explorer
):
    engine, analyser = parallel_analyser(config_data, write_config, explorer, 1)

    analyse(analyser, game())

    positions = positions_of("e4 e5 Qh5 Nc6 Bc4 Nf6 Qxf7#")
    # Where a second line is asked for, it comes right after the position that decides it.
    expected = [(position, 16, 1) for position in positions[:-1]] + [(positions[-1], 16, 0)]
    expected.insert(5, (positions[3], 16, 2))
    expected.append((positions[6], 16, 2))
    assert engine.analyses == expected


def test_never_more_positions_than_processes_are_asked_at_once_and_all_are_deferrable(
    config_data, write_config, explorer
):
    engine, analyser = parallel_analyser(config_data, write_config, explorer, 2)

    analyse(analyser, game())

    assert engine.most_at_once == 2
    assert engine.deferrable == [True] * len(engine.analyses)


def test_a_failing_position_ends_the_analysis_and_the_searches_that_still_run(
    config_data, write_config, explorer
):
    engine, analyser = parallel_analyser(config_data, write_config, explorer, 2)
    positions = positions_of("e4 e5 Qh5 Nc6 Bc4 Nf6 Qxf7#")
    engine.hanging.add(positions[3])
    engine.failing.add(positions[2])

    with pytest.raises(EngineError):
        analyse(analyser, game())

    # Nothing keeps running after the analysis has returned.
    assert engine.running == 0
    assert engine.ended_abandoned == 1


def test_abandoning_ends_the_searches_of_every_process(config_data, write_config, explorer):
    engine, analyser = parallel_analyser(config_data, write_config, explorer, 2)
    positions = positions_of("e4 e5 Qh5 Nc6 Bc4 Nf6 Qxf7#")
    engine.hanging.update(positions[:2])
    abandonment = Abandonment()
    outcome = []

    def run() -> None:
        try:
            analyser.analyse(game(), abandonment, lambda done, total: None)
        except Exception as error:
            outcome.append(error)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    assert engine.hung.acquire(timeout=10)
    assert engine.hung.acquire(timeout=10)

    abandonment.abandon()

    thread.join(10)
    assert not thread.is_alive()
    assert isinstance(outcome[0], AnalysisAbandoned)
    assert engine.running == 0


# The categories whose counts spec 4.5 compares between numbers of processes.
COUNTED_CATEGORIES = (Category.BOOK, Category.MISS, Category.MISTAKE, Category.BLUNDER)


def counted(analysis, category: Category) -> int:
    return sum(move.category == category for move in analysis.moves)


# How far the evaluation of a position may differ on another process (spec 4.5).
MOST_CENTIPAWNS_APART = 40
# Spec 4.5: a loss differs only as much as the evaluations do. It is the difference of
# two expected results, each of which a change of the evaluation moves most around 0.
MOST_LOSS_APART = 2 * (
    expected_score(PovScore(Cp(MOST_CENTIPAWNS_APART // 2), chess.WHITE), chess.WHITE)
    - expected_score(PovScore(Cp(-MOST_CENTIPAWNS_APART // 2), chess.WHITE), chess.WHITE)
)


@pytest.mark.engine
def test_two_real_processes_find_what_one_finds(
    config_data, write_config, explorer, stockfish_path, tmp_path, engine_processes
):
    config = load_config(write_config(config_data))
    # Two analyses on 1 process give the spread between repetitions (spec 4.5).
    results = []
    for index, processes in enumerate((1, 1, 2)):
        settings = config.engine.model_copy(
            update={
                "path": stockfish_path,
                "background": config.engine.background.model_copy(
                    update={"threads": 1, "hash_mb": 16, "processes": processes}
                ),
            }
        )
        engine = Engine(settings, tmp_path / f"data-{index}")
        before = len(engine_processes)
        try:
            analyser = GameAnalyser(
                engine,
                explorer,
                config.openings,
                config.classification,
                config.repertoire,
                depth=8,
            )
            results.append(analyse(analyser, game()).analysis)
        finally:
            engine.close()
        # Every process did work: the game gave each of them a search.
        assert len(engine_processes) - before == processes
    *repeated, two = results
    one = repeated[0]
    assert (one.state, one.depth, one.book_unknown) == (two.state, two.depth, two.book_unknown)
    assert one.state == "ready"
    # Spec 4.5: the moves are the same, and the counts of book moves, misses, mistakes
    # and blunders lie within the spread between repetitions. The categories of single
    # moves are not compared.
    assert [(m.uci, m.clock) for m in two.moves] == [(m.uci, m.clock) for m in one.moves]
    for category in COUNTED_CATEGORIES:
        at_one = [counted(analysis, category) for analysis in repeated]
        assert min(at_one) <= counted(two, category) <= max(at_one), category
    assert [p.mate for p in two.positions] == [p.mate for p in one.positions]
    # Stockfish keeps what it found in its hash from one search to the next, so the
    # evaluation of a position depends on which searches ran before it on the same
    # process.
    for first, second in zip(one.positions, two.positions, strict=True):
        assert (first.cp is None) == (second.cp is None)
        if first.cp is not None:
            assert first.cp == pytest.approx(second.cp, abs=MOST_CENTIPAWNS_APART)
    for first, second in zip(one.moves, two.moves, strict=True):
        assert first.loss == pytest.approx(second.loss, abs=MOST_LOSS_APART)

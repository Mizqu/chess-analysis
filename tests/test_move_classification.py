"""Move categories as the specification defines them (chapter 4.4).

Every case is a position, a move and the analyses around it, described by hand:
an evaluation from White's point of view and the engine's first line. The
expected category follows from the rules of 4.4.3. Each case is judged twice,
as written and with the colours swapped, so that Black is judged like White.

Evaluations next to the loss thresholds, for a position evaluated as even before
the move (1 / (1 + exp(-0.00368208 * cp)) worked out with decimal arithmetic):

    cp after the move    -54      -55      -110     -111     -230     -231
    loss                 0.0495   0.0505   0.0999   0.1008   0.1999   0.2007
"""

from dataclasses import dataclass, replace

import chess
import pytest
from chess.engine import Cp, Mate, PovScore, Score

from chess_analysis.config import ClassificationConfig
from chess_analysis.engine import Analysis, Line
from chess_analysis.move_classification import Category, classify_move
from chess_analysis.opening_book import BookStatus

# The starting values of the specification (chapter 7).
SETTINGS = {
    "good_max_loss": 0.05,
    "inaccuracy_max_loss": 0.10,
    "mistake_max_loss": 0.20,
    "material_loss_points": 2,
    "miss_material_gain": 3,
    "material_horizon_plies": 6,
    "min_depth": 14,
    "book_min_games": 20,
}


@dataclass(frozen=True)
class Case:
    """A move to judge; scores are from White's point of view, moves are in UCI."""

    fen: str
    move: str
    # The first line of the analysis before the move, and its evaluation.
    best: str
    before: Score
    # The evaluation after the move and the engine's line from there; no line when the
    # move ends the game.
    after: Score | None
    reply: str = ""
    # The evaluation of the position before the opponent's move that led here.
    earlier: Score | None = None
    book: BookStatus = BookStatus.OUT_OF_BOOK


def _analysis(score: Score | None, moves: str, mirrored: bool) -> Analysis:
    if score is None:
        return Analysis(())
    line = tuple(_move(uci, mirrored) for uci in moves.split())
    return Analysis((Line(PovScore(-score if mirrored else score, chess.WHITE), line),))


def _move(uci: str, mirrored: bool) -> chess.Move:
    move = chess.Move.from_uci(uci)
    if mirrored:
        move.from_square = chess.square_mirror(move.from_square)
        move.to_square = chess.square_mirror(move.to_square)
    return move


def judge(case: Case, mirrored: bool = False, **settings):
    """The classification of the case's move, with `settings` changed."""
    board = chess.Board(case.fen)
    if mirrored:
        board = board.mirror()
    # The lines of a case must be playable, or its material means nothing.
    for line in (case.best, f"{case.move} {case.reply}"):
        replayed = board.copy()
        for uci in line.split():
            move = _move(uci, mirrored)
            assert move in replayed.legal_moves, f"{uci} is not legal in {replayed.fen()}"
            replayed.push(move)
    earlier = None
    if case.earlier is not None:
        # Only the evaluation of that position matters, not its line.
        earlier = _analysis(case.earlier, "a1a2", mirrored)
    return classify_move(
        board,
        _move(case.move, mirrored),
        _analysis(case.before, case.best, mirrored),
        _analysis(case.after, case.reply, mirrored),
        ClassificationConfig(**{**SETTINGS, **settings}),
        book=case.book,
        earlier=earlier,
    )


@pytest.fixture(params=[False, True], ids=["white", "black"])
def category(request):
    def of(case: Case, **settings) -> Category:
        return judge(case, request.param, **settings).category

    return of


# Bare kings and one pawn each: no move below changes the material.
QUIET = Case(
    fen="4k3/7p/8/8/8/8/P7/4K3 w - - 0 1",
    move="e1e2",
    best="a2a4 e8e7",
    before=Cp(0),
    after=Cp(0),
    reply="e8e7 e2e3",
)

# After Ke2 Black takes the pawn on e4: one point of material is lost, which is less
# than the starting value of `material_loss_points`.
PAWN_LOST = Case(
    fen="4k3/8/5n2/3p4/4P3/2N5/8/4K3 w - - 0 1",
    move="e1e2",
    best="e4d5 f6d5",
    before=Cp(0),
    after=Cp(-231),
    reply="d5e4 e2e3",
)

# The exchange goes one capture further and White gets a pawn for the knight: three
# points are lost.
KNIGHT_LOST = replace(PAWN_LOST, reply="d5e4 c3e4 f6e4")

# The same move, answered quietly: nothing is lost.
NOTHING_LOST = replace(PAWN_LOST, reply="e8e7 e2e3")

# The engine's line takes a hanging knight (+3); the move leaves it alone.
KNIGHT_MISSED = Case(
    fen="4k3/8/8/3n4/8/8/8/3RK3 w - - 0 1",
    move="e1f2",
    best="d1d5 e8e7",
    before=Cp(300),
    after=Cp(100),
    reply="d5f4 d1d2",
)

# The engine's line takes a rook with the knight and gives the knight back (+2).
EXCHANGE_MISSED = Case(
    fen="4k3/2p5/3r4/8/4N3/8/8/4K3 w - - 0 1",
    move="e1f2",
    best="e4d6 c7d6",
    before=Cp(300),
    after=Cp(100),
    reply="d6d5 f2e3",
)


# Loss thresholds (rules 3 to 7)


@pytest.mark.parametrize(
    ("after", "expected"),
    [
        (100, Category.GOOD),
        (0, Category.GOOD),
        (-54, Category.GOOD),
        (-55, Category.INACCURACY),
        (-110, Category.INACCURACY),
        (-111, Category.MISTAKE),
        (-231, Category.MISTAKE),
    ],
)
def test_loss_decides_when_no_material_changes(after, expected, category):
    assert category(replace(QUIET, after=Cp(after))) == expected


@pytest.mark.parametrize(
    ("after", "expected"),
    [
        (-110, Category.INACCURACY),
        (-111, Category.MISTAKE),
        (-230, Category.MISTAKE),
        (-231, Category.BLUNDER),
    ],
)
def test_blunder_starts_above_its_threshold_when_material_is_lost(after, expected, category):
    assert category(replace(KNIGHT_LOST, after=Cp(after))) == expected


@pytest.mark.parametrize(
    ("threshold", "at", "below"),
    [
        ("good_max_loss", Category.GOOD, Category.INACCURACY),
        ("inaccuracy_max_loss", Category.INACCURACY, Category.MISTAKE),
        ("mistake_max_loss", Category.MISTAKE, Category.BLUNDER),
    ],
)
def test_loss_equal_to_a_threshold_does_not_exceed_it(threshold, at, below, category):
    # A won position (E = 1) becomes an even one (E = 0.5): the loss is exactly 0.5.
    case = replace(KNIGHT_LOST, before=Mate(5), after=Cp(0))
    # The tested threshold is 0.5, the others keep the three in order.
    good, inaccuracy, mistake = {
        "good_max_loss": (0.5, 0.6, 0.7),
        "inaccuracy_max_loss": (0.4, 0.5, 0.7),
        "mistake_max_loss": (0.3, 0.4, 0.5),
    }[threshold]
    thresholds = {
        "good_max_loss": good,
        "inaccuracy_max_loss": inaccuracy,
        "mistake_max_loss": mistake,
    }

    assert category(case, **thresholds) == at
    assert category(case, **{**thresholds, threshold: 0.499}) == below


def test_loss_is_measured_for_the_side_that_moves():
    case = replace(QUIET, after=Cp(-231))

    # 0.5 - 0.2993152973
    assert judge(case).loss == pytest.approx(0.2006847027, abs=1e-9)
    assert judge(case, mirrored=True).loss == pytest.approx(0.2006847027, abs=1e-9)


def test_evaluation_that_improves_is_no_loss():
    assert judge(replace(QUIET, after=Cp(300))).loss == 0


def test_black_loses_when_the_evaluation_rises():
    case = Case(
        fen="4k3/7p/8/8/8/8/P7/4K3 b - - 0 1",
        move="e8e7",
        best="h7h5 e1e2",
        before=Cp(0),
        after=Cp(231),
        reply="e1e2 e7e6",
    )

    judged = judge(case)

    assert judged.category == Category.MISTAKE
    assert judged.loss == pytest.approx(0.2006847027, abs=1e-9)
    assert judge(replace(case, after=Cp(-231))).category == Category.GOOD


# Lost material (rules 3 and 4)


def test_blunder_needs_lost_material(category):
    assert category(KNIGHT_LOST) == Category.BLUNDER
    assert category(NOTHING_LOST) == Category.MISTAKE


def test_lost_material_must_reach_the_configured_points(category):
    assert category(PAWN_LOST) == Category.MISTAKE
    assert category(PAWN_LOST, material_loss_points=1) == Category.BLUNDER
    # The queen's pawn promotes: eight points are lost.
    promotion = Case(
        fen="7k/8/8/8/8/8/p7/6K1 w - - 0 1",
        move="g1f2",
        best="g1g2 h8g8",
        before=Cp(0),
        after=Cp(-231),
        reply="a2a1q f2e2",
    )
    assert category(promotion, material_loss_points=8) == Category.BLUNDER
    assert category(promotion, material_loss_points=9) == Category.MISTAKE


def test_material_that_the_move_itself_wins_counts_against_what_the_line_takes(category):
    # Rxd5 takes a knight and loses the rook: 5 - 3 = 2 points are lost.
    case = Case(
        fen="4k3/8/4p3/3n4/8/8/8/3RK3 w - - 0 1",
        move="d1d5",
        best="d1d2 e8e7",
        before=Cp(0),
        after=Cp(-231),
        reply="e6d5 e1e2",
    )

    assert category(case, material_loss_points=2) == Category.BLUNDER
    assert category(case, material_loss_points=3) == Category.MISTAKE


# The end of the line


# After 1.Ke2 the captures on e4 are: dxe4 (-1), Nxe4 (0), Nxe4 (-3).
@pytest.mark.parametrize(
    ("horizon", "reply", "lost"),
    [
        # The last kept ply is quiet, so the capture after it is not added.
        (1, "d5e4 c3e4", 0),
        # The recapture continues the exchange beyond the horizon.
        (2, "d5e4 c3e4 e8e7", 0),
        # Every further capture of the exchange is added.
        (2, "d5e4 c3e4 f6e4 e2e3", 3),
        (3, "d5e4 c3e4 f6e4", 3),
        # A quiet ply ends the exchange; the later capture is not counted.
        (2, "d5e4 e2e3 e8e7 c3e4", 1),
        (2, "d5e4 c3e4 e8e7 e2e3 f6e4", 0),
        # A line that ends in the middle of an exchange is counted as it stands.
        (2, "d5e4", 1),
    ],
)
def test_exchange_is_finished_beyond_the_horizon(horizon, reply, lost, category):
    case = replace(PAWN_LOST, reply=reply)
    expected = {0: Category.MISTAKE, 1: Category.BLUNDER, 3: Category.BLUNDER}[lost]

    # One point counts here, so that the verdict shows what the cut includes.
    assert category(case, material_horizon_plies=horizon, material_loss_points=1) == expected
    if lost:
        # Exactly this many points are lost.
        settings = {"material_horizon_plies": horizon, "material_loss_points": lost}
        assert category(case, **settings) == Category.BLUNDER
        settings["material_loss_points"] = lost + 1
        assert category(case, **settings) == Category.MISTAKE


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        # The sixth ply captures and so does the seventh: both are counted.
        ("e8e7 e2e3 e7d7 e3d3 d5e4 c3e4", Category.MISTAKE),
        # The sixth ply captures and the seventh does not: the pawn is lost.
        ("e8e7 e2e3 e7d7 e3d3 d5e4 d3e3", Category.BLUNDER),
        # The capture is the seventh ply, after a quiet sixth one.
        ("e8e7 e2e3 e7d7 e3d3 d7d6 c3d5", Category.MISTAKE),
    ],
)
def test_line_is_cut_at_the_configured_horizon(reply, expected, category):
    assert category(replace(PAWN_LOST, reply=reply), material_loss_points=1) == expected


def test_capture_beyond_the_horizon_is_not_a_gain(category):
    # The knight falls only at the seventh ply of the engine's line.
    late = replace(KNIGHT_MISSED, best="d1d2 e8e7 e1e2 e7e6 e2f3 e6e5 d2d5")

    assert category(late) == Category.MISTAKE
    assert category(late, material_horizon_plies=7) == Category.MISS


# Missed chances (rule 4)


# 1.e4 e5 2.Nf3 Qg5 3.h3 leaves the queen to the knight (+700 before, +90 after). The
# line is one the real engine returns: White gives the d-pawn with 4.d4 exd4 5.e5 and
# only 6.c3, past the sixth ply, asks for it back, so the line is cut one pawn down.
QUEEN_MISSED_WITH_A_PAWN_DOWN = Case(
    fen="rnb1kbnr/pppp1ppp/8/4p1q1/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3",
    move="h2h3",
    best="f3g5 f8e7",
    before=Cp(700),
    after=Cp(90),
    reply="g5g6 d2d4 e5d4 e4e5 g6b6 c2c3",
)


def test_a_pawn_down_inside_the_engine_s_line_leaves_a_missed_queen_a_miss(category):
    assert category(QUEEN_MISSED_WITH_A_PAWN_DOWN) == Category.MISS
    # The line does end a pawn down: where one point counts, this is a blunder.
    assert category(QUEEN_MISSED_WITH_A_PAWN_DOWN, material_loss_points=1) == Category.BLUNDER


def test_miss_needs_a_gain_of_the_configured_size(category):
    assert category(KNIGHT_MISSED) == Category.MISS
    assert category(KNIGHT_MISSED, miss_material_gain=4) == Category.MISTAKE
    assert category(EXCHANGE_MISSED) == Category.MISTAKE
    assert category(EXCHANGE_MISSED, miss_material_gain=2) == Category.MISS


@pytest.mark.parametrize(
    ("piece", "expected"),
    # A queen instead of the pawn gains eight points, a knight only two.
    [("q", Category.MISS), ("n", Category.MISTAKE)],
)
def test_gain_counts_the_piece_that_a_pawn_promotes_to(piece, expected, category):
    case = Case(
        fen="7k/P7/8/8/8/8/8/K7 w - - 0 1",
        move="a1b1",
        best=f"a7a8{piece} h8h7",
        before=Cp(300),
        after=Cp(100),
        reply="h8g7 b1c2",
    )

    assert category(case) == expected


@pytest.mark.parametrize(
    ("after", "expected"),
    # From +300 (E = 0.7511): +36 loses 0.2180, and lower evaluations lose more.
    [(36, Category.MISS), (-300, Category.MISS), (-900, Category.MISS)],
)
def test_loss_of_a_blunder_without_lost_material_is_a_miss(after, expected, category):
    assert category(replace(KNIGHT_MISSED, after=Cp(after))) == expected


@pytest.mark.parametrize(
    ("after", "expected"),
    # From +300 (E = 0.7511): +187 loses 0.0857, +180 loses 0.0910.
    [(187, Category.INACCURACY), (180, Category.INACCURACY), (150, Category.MISS)],
)
def test_miss_needs_a_loss_above_the_inaccuracy_threshold(after, expected, category):
    assert category(replace(KNIGHT_MISSED, after=Cp(after))) == expected


def test_miss_loss_equal_to_the_inaccuracy_threshold_is_no_miss(category):
    # A won position becomes an even one while a knight waits: a loss of exactly 0.5.
    case = replace(KNIGHT_MISSED, before=Mate(5), after=Cp(0))
    thresholds = {"good_max_loss": 0.4, "inaccuracy_max_loss": 0.5, "mistake_max_loss": 0.6}

    assert category(case, **thresholds) == Category.INACCURACY
    assert category(case, **{**thresholds, "inaccuracy_max_loss": 0.499}) == Category.MISS


@pytest.mark.parametrize(
    ("after", "expected"),
    # From +300: +100 loses 0.16, -100 loses 0.34.
    [(100, Category.MISTAKE), (-100, Category.BLUNDER)],
)
def test_lost_material_rules_a_miss_out(after, expected, category):
    # The knight is left alone, and it takes the bishop on e3.
    case = replace(
        KNIGHT_MISSED,
        fen="4k3/8/8/3n4/8/4B3/8/3RK3 w - - 0 1",
        after=Cp(after),
        reply="d5e3 d1d2",
    )

    assert category(case) == expected


# The opponent's mistake before the move: the position was even, and is now better for
# the side to move. A change to +110 loses the opponent 0.0999, one to +111 0.1008.


@pytest.mark.parametrize(
    ("before", "earlier", "expected"),
    [
        (111, 0, Category.MISS),
        (110, 0, Category.MISTAKE),
        # The analysis before the opponent's move is not available.
        (111, None, Category.MISTAKE),
        # The opponent's move improved the opponent's position.
        (111, 300, Category.MISTAKE),
    ],
)
def test_not_punishing_a_mistake_is_a_miss(before, earlier, expected, category):
    case = replace(
        QUIET,
        before=Cp(before),
        earlier=None if earlier is None else Cp(earlier),
        after=Cp(-60),
    )

    assert category(case) == expected


def test_opponent_loss_equal_to_the_threshold_is_no_mistake(category):
    # The opponent goes from even (E = 0.5) to being mated: a loss of exactly 0.5.
    case = replace(QUIET, earlier=Cp(0), before=Mate(3), after=Cp(-100))
    thresholds = {"inaccuracy_max_loss": 0.5, "mistake_max_loss": 0.9}

    assert category(case, **thresholds) == Category.MISTAKE
    assert category(case, **{**thresholds, "inaccuracy_max_loss": 0.499}) == Category.MISS


def test_punishing_chance_with_lost_material_is_not_a_miss(category):
    case = replace(KNIGHT_LOST, earlier=Cp(-300), before=Cp(0))

    assert category(case) == Category.BLUNDER
    assert category(replace(case, after=Cp(-111))) == Category.MISTAKE


def test_miss_after_a_mistake_needs_a_loss_above_the_threshold(category):
    case = replace(QUIET, earlier=Cp(0), before=Cp(111), after=Cp(20))

    assert category(case) == Category.INACCURACY


# Mates


def test_allowing_a_mate_is_a_blunder_without_lost_material(category):
    assert category(replace(QUIET, after=Mate(-2))) == Category.BLUNDER


def test_allowed_mate_is_a_blunder_even_after_the_opponent_s_mistake(category):
    case = replace(KNIGHT_MISSED, earlier=Cp(0), after=Mate(-2))

    assert category(case) == Category.BLUNDER


def test_mate_already_against_the_mover_is_not_allowed_again(category):
    case = replace(QUIET, before=Mate(-4), after=Mate(-2))

    assert category(case) == Category.GOOD


def test_allowed_mate_needs_a_loss_above_the_blunder_threshold(category):
    # -500 is E = 0.137: the mate loses less than 0.20.
    assert category(replace(QUIET, before=Cp(-500), after=Mate(-3))) == Category.MISTAKE
    assert category(replace(QUIET, before=Cp(-1000), after=Mate(-3))) == Category.GOOD


@pytest.mark.parametrize("after", [Cp(500), Cp(0)])
def test_losing_the_own_mate_is_not_an_allowed_mate(after, category):
    assert category(replace(QUIET, before=Mate(3), after=after)) == Category.MISTAKE


def test_keeping_a_mate_is_no_loss(category):
    assert category(replace(QUIET, before=Mate(3), after=Mate(7))) == Category.GOOD


def test_another_move_that_mates_is_good(category):
    case = Case(
        fen="6k1/5ppp/8/8/8/8/5PPP/RR4K1 w - - 0 1",
        move="b1b8",
        best="a1a8",
        before=Mate(1),
        after=None,
    )

    assert category(case) == Category.GOOD


def test_stalemate_in_a_won_position_is_judged_as_a_draw():
    case = Case(
        fen="7k/8/5K2/8/8/8/8/6Q1 w - - 0 1",
        move="g1g6",
        best="g1g7",
        before=Mate(1),
        after=None,
    )

    for mirrored in (False, True):
        judged = judge(case, mirrored)
        assert judged.loss == 0.5
        # No material is lost, so even this loss is no blunder.
        assert judged.category == Category.MISTAKE
        assert judge(replace(case, earlier=Cp(0)), mirrored).category == Category.MISS


def test_missing_analysis_of_a_running_game_is_refused():
    with pytest.raises(ValueError, match="analiz"):
        judge(replace(QUIET, after=None, reply=""))


# Priorities (rules 1 and 2)

# One case for every rule below "best"; each also holds with the move as the best one.
LOWER_RULES = {
    Category.BLUNDER: KNIGHT_LOST,
    Category.MISS: KNIGHT_MISSED,
    Category.MISTAKE: NOTHING_LOST,
    Category.INACCURACY: replace(QUIET, after=Cp(-55)),
    Category.GOOD: QUIET,
}


@pytest.mark.parametrize("expected", LOWER_RULES)
def test_first_move_of_the_line_is_best_whatever_follows(expected, category):
    case = LOWER_RULES[expected]

    assert category(case) == expected
    # The move is now the engine's own; everything else stays as in the case.
    assert category(replace(case, best=case.move)) == Category.BEST


@pytest.mark.parametrize("expected", LOWER_RULES)
def test_book_move_comes_before_every_other_category(expected, category):
    case = replace(LOWER_RULES[expected], book=BookStatus.BOOK)

    assert category(case) == Category.BOOK
    assert category(replace(case, best=case.move)) == Category.BOOK


def test_book_move_still_has_its_loss():
    judged = judge(replace(PAWN_LOST, book=BookStatus.BOOK))

    assert judged.loss == pytest.approx(0.2006847027, abs=1e-9)
    assert not judged.book_unknown


@pytest.mark.parametrize(
    ("book", "unknown"),
    [(BookStatus.OUT_OF_BOOK, False), (BookStatus.UNKNOWN, True)],
)
def test_missing_theory_is_marked_and_the_move_judged_without_it(book, unknown):
    judged = judge(replace(KNIGHT_LOST, book=book))

    assert judged.category == Category.BLUNDER
    assert judged.book_unknown is unknown


def test_there_are_seven_categories():
    assert {category.value for category in Category} == {
        "book",
        "best",
        "good",
        "inaccuracy",
        "mistake",
        "blunder",
        "miss",
    }

"""Move categories as the specification defines them (position games specification
4.8, with the loss and material rules of the games specification 4.4).

Every case is a position, a move and the analyses around it, described by hand:
an evaluation from White's point of view and the engine's first line, and where a
rule asks for it the lines of the analysis with two lines and the opponent's move
that led to the position. The expected category follows from the rules. Most cases
are judged twice, as written and with the colours swapped, so that Black is judged
like White.

Evaluations next to the loss thresholds, for a position evaluated as even before
the move (1 / (1 + exp(-0.00368208 * cp)) worked out with decimal arithmetic):

    cp after the move    -54      -55      -110     -111     -230     -231
    loss                 0.0495   0.0505   0.0999   0.1008   0.1999   0.2007

    cp after the move    -21      -22
    loss                 0.0193   0.0202

Further expected results: cp 0 is 0.5 and cp -1 0.4991; cp -596 is 0.1002 and cp
-600 less than 0.1; cp 596 is 0.8998 and cp 597 0.9001; from cp 100 (0.5910), cp 78
(0.5713) loses 0.0197 and cp 77 (0.5704) loses 0.0206.
"""

from dataclasses import dataclass, replace

import chess
import pytest
from chess.engine import Cp, Mate, PovScore, Score

from chess_analysis.config import ClassificationConfig
from chess_analysis.engine import Analysis, Line
from chess_analysis.move_classification import (
    Category,
    classify_move,
    needs_second_line,
)
from chess_analysis.opening_book import BookStatus

# The starting values of the specification (chapter 7).
SETTINGS = {
    "excellent_max_loss": 0.02,
    "great_min_gap": 0.10,
    "brilliant_min_sacrifice": 2,
    "brilliant_min_result": 0.50,
    "brilliant_max_alternative": 0.90,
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
    # The opponent's move that led to the position; `fen` is then the one before it.
    last: str = ""
    # The lines of the analysis of the position with two lines, best first, each as
    # its first move and its evaluation; empty when there is no such analysis.
    two_lines: tuple[tuple[str, Score], ...] = ()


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


def _position(case: Case, mirrored: bool) -> chess.Board:
    """The board on which the case's move is made, with the opponent's move on it."""
    board = chess.Board(case.fen)
    if mirrored:
        board = board.mirror()
    if case.last:
        move = _move(case.last, mirrored)
        assert move in board.legal_moves, f"{case.last} is not legal in {board.fen()}"
        board.push(move)
    return board


def _two_lines(case: Case, mirrored: bool) -> Analysis | None:
    if not case.two_lines:
        return None
    return Analysis(
        tuple(_analysis(score, uci, mirrored).lines[0] for uci, score in case.two_lines)
    )


def _arguments(case: Case, mirrored: bool) -> tuple:
    """The position, the move and the analyses before and after it."""
    board = _position(case, mirrored)
    # The lines of a case must be playable, or its material means nothing.
    for line in (case.best, f"{case.move} {case.reply}"):
        replayed = board.copy()
        for uci in line.split():
            move = _move(uci, mirrored)
            assert move in replayed.legal_moves, f"{uci} is not legal in {replayed.fen()}"
            replayed.push(move)
    return (
        board,
        _move(case.move, mirrored),
        _analysis(case.before, case.best, mirrored),
        _analysis(case.after, case.reply, mirrored),
    )


def judge(case: Case, mirrored: bool = False, **settings):
    """The classification of the case's move, with `settings` changed."""
    arguments = _arguments(case, mirrored)
    earlier = None
    if case.earlier is not None:
        # Only the evaluation of that position matters, not its line.
        earlier = _analysis(case.earlier, "a1a2", mirrored)
    return classify_move(
        *arguments,
        ClassificationConfig(**{**SETTINGS, **settings}),
        book=case.book,
        earlier=earlier,
        two_lines=_two_lines(case, mirrored),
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
        (100, Category.EXCELLENT),
        (0, Category.EXCELLENT),
        (-21, Category.EXCELLENT),
        (-22, Category.GOOD),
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
        ("excellent_max_loss", Category.EXCELLENT, Category.GOOD),
        ("good_max_loss", Category.GOOD, Category.INACCURACY),
        ("inaccuracy_max_loss", Category.INACCURACY, Category.MISTAKE),
        ("mistake_max_loss", Category.MISTAKE, Category.BLUNDER),
    ],
)
def test_loss_equal_to_a_threshold_does_not_exceed_it(threshold, at, below, category):
    # A won position (E = 1) becomes an even one (E = 0.5): the loss is exactly 0.5.
    case = replace(KNIGHT_LOST, before=Mate(5), after=Cp(0))
    # The tested threshold is 0.5, the others keep the four in order.
    excellent, good, inaccuracy, mistake = {
        "excellent_max_loss": (0.5, 0.6, 0.65, 0.7),
        "good_max_loss": (0.02, 0.5, 0.6, 0.7),
        "inaccuracy_max_loss": (0.02, 0.4, 0.5, 0.7),
        "mistake_max_loss": (0.02, 0.3, 0.4, 0.5),
    }[threshold]
    thresholds = {
        "excellent_max_loss": excellent,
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
    assert judge(replace(case, after=Cp(-231))).category == Category.EXCELLENT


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


def test_two_pawns_down_inside_the_engine_s_line_make_a_missed_queen_a_blunder(category):
    # Another line the real engine returns here, rarely: Black takes the g-pawn with
    # 4...Qxg2 and the h-pawn with 5...Qxh3, the sixth ply of the line.
    case = replace(QUEEN_MISSED_WITH_A_PAWN_DOWN, reply="g5g6 f1e2 g6g2 h1g1 g2h3 b1c3")

    assert category(case) == Category.BLUNDER
    # Exactly two points are lost.
    assert category(case, material_loss_points=3) == Category.MISS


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

    assert category(case) == Category.EXCELLENT


def test_allowed_mate_needs_a_loss_above_the_blunder_threshold(category):
    # -500 is E = 0.137: the mate loses less than 0.20.
    assert category(replace(QUIET, before=Cp(-500), after=Mate(-3))) == Category.MISTAKE
    assert category(replace(QUIET, before=Cp(-1000), after=Mate(-3))) == Category.GOOD


@pytest.mark.parametrize("after", [Cp(500), Cp(0)])
def test_losing_the_own_mate_is_not_an_allowed_mate(after, category):
    assert category(replace(QUIET, before=Mate(3), after=after)) == Category.MISTAKE


def test_keeping_a_mate_is_no_loss(category):
    assert category(replace(QUIET, before=Mate(3), after=Mate(7))) == Category.EXCELLENT


def test_another_move_that_mates_is_excellent(category):
    case = Case(
        fen="6k1/5ppp/8/8/8/8/5PPP/RR4K1 w - - 0 1",
        move="b1b8",
        best="a1a8",
        before=Mate(1),
        after=None,
    )

    assert category(case) == Category.EXCELLENT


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
    Category.GOOD: replace(QUIET, after=Cp(-22)),
    Category.EXCELLENT: QUIET,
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


def test_there_are_ten_categories():
    assert [category.value for category in Category] == [
        "book",
        "brilliant",
        "great",
        "best",
        "excellent",
        "good",
        "inaccuracy",
        "mistake",
        "blunder",
        "miss",
    ]


def test_an_excellent_move_may_lose_material(category):
    # The excellent move comes before the rules of the errors.
    assert category(replace(KNIGHT_LOST, after=Cp(0))) == Category.EXCELLENT


# A sacrifice (4.8.1). The move is not the engine's own, loses nothing and leaves an
# even position, so that it is brilliant exactly when it gives a piece up, and
# excellent otherwise.

# 1.Ne5 puts the knight where the pawn d6 takes it for nothing.
SACRIFICE = Case(
    fen="4k3/8/3p4/8/8/5N2/8/4K3 w - - 0 1",
    move="f3e5",
    best="e1e2 e8e7",
    before=Cp(0),
    after=Cp(0),
    reply="d6e5 e1e2",
)


def _offered(fen: str, move: str = "f3e5", best: str = "e1e2") -> Case:
    return replace(SACRIFICE, fen=fen, move=move, best=best, reply="")


@pytest.mark.parametrize(
    ("case", "points"),
    [
        pytest.param(SACRIFICE, 3, id="a knight offered to a pawn"),
        pytest.param(
            _offered("6k1/8/3p4/4n3/8/8/8/4R1K1 w - - 0 1", move="e1e5", best="g1f2"),
            2,
            id="the exchange: a rook for a knight that a pawn defends",
        ),
        pytest.param(
            _offered("4k3/8/3p4/8/3P4/5N2/8/4K3 w - - 0 1"), 2, id="a knight for a pawn"
        ),
        pytest.param(
            _offered("4k3/8/3p4/8/4K3/5N2/8/8 w - - 0 1", best="e4d3"),
            2,
            id="the king takes back",
        ),
        pytest.param(
            _offered("8/8/4k3/8/8/5N2/8/4K3 w - - 0 1"),
            3,
            id="the king takes an undefended piece",
        ),
        pytest.param(
            _offered("3rk3/8/2n5/8/3P4/5N2/8/3K4 w - - 0 1", best="d1e2"),
            3,
            id="the defender is pinned",
        ),
        pytest.param(
            _offered("4k3/3n4/8/8/8/5N2/B7/4K3 w - - 0 1"),
            3,
            id="the attacker is free to take",
        ),
        # dxe5 dxe5 Qxe5: a knight and a pawn for a pawn.
        pytest.param(
            _offered("4k3/4q3/3p4/8/3P4/5N2/8/3K4 w - - 0 1", best="d1c2"),
            3,
            id="the exchange runs over three captures",
        ),
    ],
)
def test_a_sacrifice_is_what_the_exchange_on_the_square_wins(case, points, category):
    assert category(case, brilliant_min_sacrifice=points) == Category.BRILLIANT
    assert category(case, brilliant_min_sacrifice=points + 1) == Category.EXCELLENT


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(
            _offered("4k3/8/3p4/8/4P3/8/8/4K3 w - - 0 1", move="e4e5"),
            id="a pawn is no piece",
        ),
        pytest.param(
            _offered("4k3/8/3p4/4n3/8/5N2/8/4K3 w - - 0 1"),
            id="the move takes a piece of the same value",
        ),
        pytest.param(
            _offered("4k3/8/2n5/8/3P4/5N2/8/2K5 w - - 0 1", best="c1c2"),
            id="a defended piece attacked by its equal",
        ),
        pytest.param(
            _offered("3rk3/8/2n5/8/3P4/5N2/8/2K5 w - - 0 1", best="c1c2"),
            id="the defender is not pinned",
        ),
        pytest.param(
            _offered("4k3/3n4/8/1B6/8/5N2/8/4K3 w - - 0 1"), id="the attacker is pinned"
        ),
        pytest.param(
            _offered("8/8/4k3/8/3P4/5N2/8/4K3 w - - 0 1"),
            id="the king may not take a defended piece",
        ),
        # Qxe5 dxe5 would cost Black the queen, so nobody takes.
        pytest.param(
            _offered("4k3/4q3/8/8/3P4/5N2/8/3K4 w - - 0 1", best="d1c2"),
            id="no capture pays",
        ),
    ],
)
def test_a_piece_that_cannot_be_won_is_no_sacrifice(case, category):
    assert category(case, brilliant_min_sacrifice=1) == Category.EXCELLENT


# A piece that the move leaves where it is counts when it could not be won before the
# opponent's move: here the knight on e5, to which a pawn comes on d6.
LEFT_TO_BE_TAKEN = Case(
    fen="4k3/3p4/8/4N3/8/8/8/4K3 b - - 0 1",
    last="d7d6",
    move="e1e2",
    best="e1d2 e8e7",
    before=Cp(0),
    after=Cp(0),
)


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        pytest.param(LEFT_TO_BE_TAKEN, Category.BRILLIANT, id="newly attacked"),
        pytest.param(
            replace(LEFT_TO_BE_TAKEN, fen="4k3/7p/3p4/4N3/8/8/8/4K3 b - - 0 1", last="h7h6"),
            Category.EXCELLENT,
            id="to be won since the previous move",
        ),
        pytest.param(
            replace(LEFT_TO_BE_TAKEN, fen="4k3/8/3p4/4N3/8/8/8/4K3 w - - 0 1", last=""),
            Category.EXCELLENT,
            id="no previous move: only the moved piece counts",
        ),
        # Bxd4 takes the pawn that defended the knight against its equal on c6.
        pytest.param(
            replace(
                LEFT_TO_BE_TAKEN,
                fen="4k3/8/1bn5/4N3/3P4/8/8/4K3 b - - 0 1",
                last="b6d4",
                best="e1f1 e8e7",
            ),
            Category.BRILLIANT,
            id="the defender was taken",
        ),
        # The knight leaves a square where it could be taken for another such square.
        pytest.param(
            replace(
                LEFT_TO_BE_TAKEN,
                fen="4k3/7p/3p4/4N3/8/8/8/4K3 b - - 0 1",
                last="h7h6",
                move="e5d7",
                best="e1e2 e8e7",
            ),
            Category.BRILLIANT,
            id="the moved piece counts however it stood",
        ),
        # Bxg4 wins a rook while the knight stays to be taken: 3 - 5.
        pytest.param(
            replace(
                LEFT_TO_BE_TAKEN,
                fen="4k3/3p4/8/4N3/6r1/8/8/3BK3 b - - 0 1",
                move="d1g4",
                best="e1e2 e8e7",
            ),
            Category.EXCELLENT,
            id="the move takes more than it leaves",
        ),
    ],
)
def test_a_piece_left_where_it_is_counts_only_when_newly_to_be_won(case, expected, category):
    assert category(case) == expected


# 1...d5 forks the knights on c4 and e4. 2.Nc5 saves one; no move saves both, so the
# other one is lost by force and not sacrificed.
FORK = Case(
    fen="7k/8/3p4/8/2N1N3/8/8/6K1 b - - 0 1",
    last="d6d5",
    move="e4c5",
    best="c4e5 h8g8",
    before=Cp(0),
    after=Cp(0),
)


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        pytest.param(FORK, Category.EXCELLENT, id="a fork: every move loses a knight"),
        # Nf6+ and Ra8+ give check, which only delays the capture of the other knight.
        pytest.param(
            replace(
                FORK,
                fen="6k1/8/3p4/8/2N1N3/8/8/R5K1 b - - 0 1",
                best="c4e5 g8f8",
            ),
            Category.EXCELLENT,
            id="a fork that checks cannot answer",
        ),
        pytest.param(
            replace(FORK, fen="8/7k/3p4/8/2N1N3/8/8/6K1 b - - 0 1", best="c4e5 h7g8"),
            Category.EXCELLENT,
            id="a knight that gives check cannot save both",
        ),
        # The knight walks to f6, where the king takes it: that piece is given up by the move.
        pytest.param(
            replace(
                FORK,
                fen="8/6k1/3p4/8/2N1N3/8/8/6K1 b - - 0 1",
                move="e4f6",
                best="c4e5 g7f8",
            ),
            Category.BRILLIANT,
            id="the piece that the move puts en prise counts even in a fork",
        ),
        pytest.param(
            replace(FORK, move="c4e5", best="e4c5 h8g8"),
            Category.EXCELLENT,
            id="the same fork, the other knight saved",
        ),
        # The knight on g5 has been attacked by the pawn on h6 for long, so it is not
        # newly to be won, and moving the knight on e5 would leave nothing to win.
        pytest.param(
            replace(
                LEFT_TO_BE_TAKEN,
                fen="4k3/3p4/7p/4N1N1/8/8/8/4K3 b - - 0 1",
            ),
            Category.BRILLIANT,
            id="an older threat does not make the new one forced",
        ),
    ],
)
def test_a_loss_that_every_move_has_is_no_sacrifice(case, expected, category):
    assert category(case) == expected


def test_what_the_move_takes_is_taken_off_what_it_leaves(category):
    # Bxg4 wins a pawn while the knight stays to be taken: 3 - 1.
    case = replace(
        LEFT_TO_BE_TAKEN,
        fen="4k3/3p4/8/4N3/6p1/8/8/3BK3 b - - 0 1",
        move="d1g4",
        best="e1e2 e8e7",
    )

    assert category(case, brilliant_min_sacrifice=2) == Category.BRILLIANT
    assert category(case, brilliant_min_sacrifice=3) == Category.EXCELLENT


def test_a_move_that_mates_gives_nothing_up(category):
    # The knight on e5 is attacked anew, but Black has no move left to take it with.
    case = Case(
        fen="6k1/3p1ppp/8/4N3/8/8/5PPP/R5K1 b - - 0 1",
        last="d7d6",
        move="a1a8",
        best="g1f1 g8f8",
        before=Mate(1),
        after=None,
    )

    assert category(case, brilliant_max_alternative=1.0) == Category.EXCELLENT
    # The same position with a quiet move instead leaves the knight to the pawn.
    quiet = replace(case, move="g1f1", best="h2h3 g8f8", before=Cp(0), after=Cp(0))
    assert category(quiet) == Category.BRILLIANT


# 1.a8=Q puts the new queen where the rook takes it; no other piece of White is left.
PROMOTION = Case(
    fen="1r5k/P7/8/8/8/8/8/6K1 w - - 0 1",
    move="a7a8q",
    best="a7a8q b8a8",
    before=Cp(0),
    after=Cp(0),
    reply="b8a8 g1f2",
    two_lines=(("a7a8q", Cp(0)), ("g1f2", Cp(0))),
)


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(PROMOTION, id="a queen that can be taken"),
        pytest.param(
            replace(PROMOTION, move="a7a8n", best="a7a8n b8a8"), id="a knight that can be taken"
        ),
        # axb8=Q Rxb8: the new queen on the square of the bishop that it takes.
        pytest.param(
            replace(
                PROMOTION,
                fen="1b5r/P6k/8/8/8/8/8/6K1 w - - 0 1",
                move="a7b8q",
                best="a7b8q h8b8",
                reply="h8b8 g1f2",
                two_lines=(("a7b8q", Cp(0)), ("g1f2", Cp(0))),
            ),
            id="a capture that promotes",
        ),
        # With a previous move, before which nothing stood on the square.
        pytest.param(
            replace(PROMOTION, fen="1r4k1/P7/8/8/8/8/8/6K1 b - - 0 1", last="g8h8"),
            id="after a move of the opponent",
        ),
    ],
)
def test_the_piece_that_a_pawn_promotes_to_is_not_sacrificed_by_that_move(case, category):
    assert category(case, brilliant_min_sacrifice=1) == Category.BEST
    arguments = _arguments(case, False)
    settings = ClassificationConfig(**{**SETTINGS, "brilliant_min_sacrifice": 1})
    # Too little result to be great, so that only a sacrifice would ask for two lines.
    strict = settings.model_copy(update={"great_min_gap": 0.99})
    assert needs_second_line(*arguments, strict, book=case.book) is False


# 1.a8=Q leaves the knight, to which a pawn has just come, to be taken.
PROMOTION_BESIDE_A_PIECE = Case(
    fen="8/P2p3k/8/4N3/8/8/8/6K1 b - - 0 1",
    last="d7d6",
    move="a7a8q",
    best="a7a8q h7h6",
    before=Cp(0),
    after=Cp(0),
    two_lines=(("a7a8q", Cp(0)), ("g1f2", Cp(0))),
)


def test_another_piece_left_by_a_promoting_move_is_still_sacrificed(category):
    assert category(PROMOTION_BESIDE_A_PIECE) == Category.BRILLIANT
    arguments = _arguments(PROMOTION_BESIDE_A_PIECE, False)
    strict = ClassificationConfig(**{**SETTINGS, "great_min_gap": 0.99})
    assert needs_second_line(*arguments, strict, book=BookStatus.OUT_OF_BOOK) is True


# Brilliant (4.8.2)


@pytest.mark.parametrize(
    ("before", "after", "settings", "expected"),
    [
        # The position after the move is no worse than even for its side.
        (0, 0, {}, Category.BRILLIANT),
        (0, -1, {}, Category.EXCELLENT),
        (0, -1, {"brilliant_min_result": 0.499}, Category.BRILLIANT),
        # The move loses at most what an excellent one loses.
        (100, 78, {}, Category.BRILLIANT),
        (100, 77, {}, Category.GOOD),
        # The alternative, the engine's own move, was not winning anyway.
        (596, 596, {}, Category.BRILLIANT),
        (597, 597, {}, Category.EXCELLENT),
        (0, 0, {"brilliant_max_alternative": 0.5}, Category.EXCELLENT),
        (0, 0, {"brilliant_max_alternative": 0.501}, Category.BRILLIANT),
    ],
)
def test_a_sacrifice_beside_the_engine_s_move_is_brilliant_within_the_thresholds(
    before, after, settings, expected, category
):
    case = replace(SACRIFICE, before=Cp(before), after=Cp(after))

    assert category(case, **settings) == expected


def test_a_sacrifice_when_another_move_mates_is_not_brilliant(category):
    case = replace(SACRIFICE, before=Mate(3), after=Mate(3))

    assert category(case) == Category.EXCELLENT


def test_two_lines_do_not_decide_about_a_move_other_than_the_engine_s(category):
    case = replace(SACRIFICE, two_lines=(("e1e2", Cp(900)), ("e1d2", Cp(900))))

    assert category(case) == Category.BRILLIANT


# The same sacrifice as the engine's own move: the alternative comes from the analysis
# with two lines.
BEST_SACRIFICE = replace(
    SACRIFICE, best="f3e5 d6e5", two_lines=(("f3e5", Cp(0)), ("e1e2", Cp(0)))
)


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        pytest.param({}, Category.BRILLIANT, id="an even alternative"),
        pytest.param({"two_lines": ()}, Category.BEST, id="no analysis with two lines"),
        pytest.param({"two_lines": (("f3e5", Cp(0)),)}, Category.BEST, id="no other line"),
        # The first line of A(P) is winning, but what else there is to play is not.
        pytest.param(
            {
                "before": Cp(800),
                "after": Cp(800),
                "two_lines": (("f3e5", Cp(800)), ("e1e2", Cp(0))),
            },
            Category.BRILLIANT,
            id="the alternative is the second line",
        ),
        pytest.param(
            {
                "before": Cp(600),
                "after": Cp(600),
                "two_lines": (("f3e5", Cp(600)), ("e1e2", Cp(596))),
            },
            Category.BRILLIANT,
            id="an alternative just short of winning",
        ),
        pytest.param(
            {
                "before": Cp(600),
                "after": Cp(600),
                "two_lines": (("f3e5", Cp(600)), ("e1e2", Cp(597))),
            },
            Category.BEST,
            id="a winning alternative",
        ),
        # The two searches may order the moves differently.
        pytest.param(
            {"two_lines": (("e1e2", Cp(0)), ("f3e5", Cp(0)))},
            Category.BRILLIANT,
            id="another move is first of two lines",
        ),
        pytest.param(
            {"two_lines": (("e1e2", Cp(600)), ("f3e5", Cp(0)))},
            Category.BEST,
            id="a winning move is first of two lines",
        ),
        pytest.param(
            {"before": Cp(-1), "after": Cp(-1)}, Category.BEST, id="worse than even"
        ),
        pytest.param(
            {"two_lines": (("f3e5", Cp(0)), ("e1e2", Cp(-900)))},
            Category.BRILLIANT,
            id="brilliant comes before great",
        ),
    ],
)
def test_the_engine_s_own_sacrifice_needs_an_alternative_that_does_not_win(
    changes, expected, category
):
    assert category(replace(BEST_SACRIFICE, **changes)) == expected


# The only legal move blocks the check, and the rook can then be taken.
ONLY_MOVE_SACRIFICE = Case(
    fen="7k/8/8/8/2R5/8/6PP/r6K w - - 0 1",
    move="c4c1",
    best="c4c1 a1c1",
    before=Cp(0),
    after=Cp(0),
    two_lines=(("c4c1", Cp(0)),),
)


def test_the_only_legal_move_is_not_brilliant(category):
    assert category(ONLY_MOVE_SACRIFICE) == Category.BEST


# Great (4.8.3)

# The engine's move, and the second best one loses a little more than 0.10.
GREAT = replace(QUIET, best="e1e2 e8e7", two_lines=(("e1e2", Cp(0)), ("a2a3", Cp(-111))))


@pytest.mark.parametrize(
    ("changes", "settings", "expected"),
    [
        pytest.param({}, {}, Category.GREAT, id="a gap above the threshold"),
        pytest.param(
            {"two_lines": (("e1e2", Cp(0)), ("a2a3", Cp(-110)))},
            {},
            Category.BEST,
            id="a gap below the threshold",
        ),
        pytest.param(
            {"before": Mate(5), "two_lines": (("e1e2", Mate(5)), ("a2a3", Cp(0)))},
            {"great_min_gap": 0.5},
            Category.GREAT,
            id="a gap equal to the threshold",
        ),
        pytest.param(
            {"before": Mate(5), "two_lines": (("e1e2", Mate(5)), ("a2a3", Cp(0)))},
            {"great_min_gap": 0.501},
            Category.BEST,
            id="a gap just under a raised threshold",
        ),
        pytest.param(
            {"before": Mate(3), "two_lines": (("e1e2", Mate(3)), ("a2a3", Mate(5)))},
            {},
            Category.BEST,
            id="both lines mate",
        ),
        pytest.param({"two_lines": ()}, {}, Category.BEST, id="no analysis with two lines"),
        pytest.param(
            {"two_lines": (("e1e2", Cp(0)),)}, {}, Category.BEST, id="one line only"
        ),
        pytest.param(
            {"two_lines": (("a2a3", Cp(0)), ("e1e2", Cp(-300)))},
            {},
            Category.BEST,
            id="another move is first of two lines",
        ),
        pytest.param(
            {"best": "a2a4 e8e7"},
            {},
            Category.EXCELLENT,
            id="another move is first of one line",
        ),
    ],
)
def test_the_one_move_that_keeps_the_result_is_great(changes, settings, expected, category):
    assert category(replace(GREAT, **changes), **settings) == expected


# The only legal move, with a second line that no engine would give.
ONLY_MOVE = Case(
    fen="k5r1/8/8/8/8/8/8/7K w - - 0 1",
    move="h1h2",
    best="h1h2 a8b8",
    before=Cp(0),
    after=Cp(0),
    two_lines=(("h1h2", Cp(0)), ("h1g1", Cp(-900))),
)


def test_the_only_legal_move_is_not_great(category):
    assert category(ONLY_MOVE) == Category.BEST


# Black's pawn takes a knight on d5, and White's pawn takes back.
RECAPTURE = Case(
    fen="4k3/8/2p5/3N2p1/4P2P/8/8/4K3 b - - 0 1",
    last="c6d5",
    move="e4d5",
    best="e4d5 e8e7",
    before=Cp(0),
    after=Cp(0),
    two_lines=(("e4d5", Cp(0)), ("e1e2", Cp(-300))),
)


def _best_of_two(case: Case, move: str) -> Case:
    return replace(
        case,
        move=move,
        best=f"{move} e8e7",
        two_lines=((move, Cp(0)), ("e1d1", Cp(-300))),
    )


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        pytest.param(RECAPTURE, Category.BEST, id="takes back"),
        pytest.param(_best_of_two(RECAPTURE, "h4g5"), Category.GREAT, id="takes elsewhere"),
        pytest.param(_best_of_two(RECAPTURE, "e1e2"), Category.GREAT, id="does not take"),
        pytest.param(
            replace(RECAPTURE, fen="4k3/8/3p4/8/4P3/8/8/4K3 b - - 0 1", last="d6d5"),
            Category.GREAT,
            id="takes a piece that came there without taking",
        ),
        pytest.param(
            replace(RECAPTURE, fen="4k3/8/8/3p4/4P3/8/8/4K3 w - - 0 1", last=""),
            Category.GREAT,
            id="no previous move",
        ),
    ],
)
def test_a_simple_recapture_is_not_great(case, expected, category):
    assert category(case) == expected


@pytest.mark.parametrize(
    "case",
    [SACRIFICE, BEST_SACRIFICE, GREAT],
    ids=["brilliant", "brilliant engine move", "great"],
)
def test_book_move_comes_before_brilliant_and_great(case, category):
    assert category(case) in (Category.BRILLIANT, Category.GREAT)
    assert category(replace(case, book=BookStatus.BOOK)) == Category.BOOK


# When the analysis with two lines is needed (4.8.4)

# Rxe5 takes back on e5 and gives the rook for the knight.
SACRIFICING_RECAPTURE = Case(
    fen="6k1/8/2np4/4P3/8/8/8/4R1K1 b - - 0 1",
    last="c6e5",
    move="e1e5",
    best="e1e5 d6e5",
    before=Cp(0),
    after=Cp(0),
)


@pytest.mark.parametrize("mirrored", [False, True], ids=["white", "black"])
@pytest.mark.parametrize(
    ("case", "needed"),
    [
        pytest.param(replace(GREAT, two_lines=()), True, id="may be great"),
        pytest.param(replace(GREAT, book=BookStatus.BOOK), False, id="a book move"),
        pytest.param(replace(GREAT, book=BookStatus.UNKNOWN), True, id="theory unknown"),
        pytest.param(QUIET, False, id="not the engine's move"),
        pytest.param(SACRIFICE, False, id="a sacrifice beside the engine's move"),
        pytest.param(ONLY_MOVE, False, id="the only legal move"),
        pytest.param(ONLY_MOVE_SACRIFICE, False, id="the only legal move, a sacrifice"),
        pytest.param(
            replace(GREAT, before=Cp(-596), after=Cp(-596)),
            True,
            id="enough result for a gap",
        ),
        pytest.param(
            replace(GREAT, before=Cp(-600), after=Cp(-600)),
            False,
            id="too little result for a gap",
        ),
        pytest.param(RECAPTURE, False, id="a simple recapture"),
        pytest.param(
            replace(RECAPTURE, fen="4k3/8/8/3p4/4P3/8/8/4K3 w - - 0 1", last=""),
            True,
            id="a capture without a previous move",
        ),
        pytest.param(BEST_SACRIFICE, True, id="may be brilliant or great"),
        pytest.param(SACRIFICING_RECAPTURE, True, id="a recapture that may be brilliant"),
        pytest.param(
            replace(SACRIFICING_RECAPTURE, after=Cp(-1)),
            False,
            id="a recapture that leaves too little to be brilliant",
        ),
        pytest.param(
            replace(BEST_SACRIFICE, before=Cp(-900)),
            True,
            id="may be brilliant, not great",
        ),
        pytest.param(
            replace(BEST_SACRIFICE, after=Cp(-1)), True, id="may be great, not brilliant"
        ),
        pytest.param(
            replace(BEST_SACRIFICE, before=Cp(-900), after=Cp(-900)),
            False,
            id="a sacrifice in a lost position",
        ),
        pytest.param(
            Case(
                fen="6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1",
                move="a1a8",
                best="a1a8",
                before=Mate(1),
                after=None,
            ),
            True,
            id="a mate may be great",
        ),
    ],
)
def test_two_lines_are_needed_only_where_they_can_change_the_category(
    case, needed, mirrored
):
    asked = needs_second_line(
        *_arguments(case, mirrored), ClassificationConfig(**SETTINGS), book=case.book
    )

    assert asked is needed


def test_judging_a_move_leaves_the_board_as_it_was():
    arguments = _arguments(LEFT_TO_BE_TAKEN, False)
    board = arguments[0]
    fen, moves = board.fen(), list(board.move_stack)
    settings = ClassificationConfig(**SETTINGS)

    needs_second_line(*arguments, settings, book=BookStatus.OUT_OF_BOOK)
    classify_move(*arguments, settings, book=BookStatus.OUT_OF_BOOK)

    assert (board.fen(), board.move_stack) == (fen, moves)

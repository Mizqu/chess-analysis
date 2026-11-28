"""Rule 4.3 of the specification: the opponent's mistakes along a main line."""

import threading

import pytest
from chess.engine import Mate
from repertoire_fakes import CARO_KANN, Engine, Explorer, board_after, build

from chess_analysis.config import Opening
from chess_analysis.engine import EngineError

# Centipawns relative to a level best move: a loss of 0.0505 and of 0.0496.
MISTAKE = -55
NOT_A_MISTAKE = -54


def mistakes(explorer, engine, opening=None, **changes):
    arguments = (opening,) if opening else ()
    return build(explorer, engine, *arguments, **changes).variants[0].mistakes


@pytest.mark.parametrize(
    ("common", "rare", "centipawns", "listed"),
    [
        (900, 100, MISTAKE, True),
        (900, 100, NOT_A_MISTAKE, False),
        (900, 99, MISTAKE, False),
        # 100 of 3333 games: a share of 0.0300.
        (3233, 100, MISTAKE, True),
        # 100 of 3400 games: a share of 0.029.
        (3300, 100, MISTAKE, False),
    ],
)
def test_a_mistake_needs_the_share_the_games_and_the_loss(common, rare, centipawns, listed):
    explorer, engine = Explorer(), Engine()
    explorer.add("c4", e5=common, b5=rare)
    engine.rate("c4", b5=centipawns)

    found = mistakes(explorer, engine, variant_count=1)

    assert [mistake.move.san for mistake in found] == (["b5"] if listed else [])


def test_a_mistake_is_recorded_with_its_position_share_and_loss():
    explorer, engine = Explorer(), Engine()
    explorer.add("c4", e5=900, b5=100)
    engine.rate("c4", b5=-100)

    [mistake] = mistakes(explorer, engine)

    assert (mistake.ply, mistake.move.uci, mistake.games) == (0, "b7b5", 100)
    assert mistake.move.fen == board_after("c4 b5").fen()
    assert mistake.share == pytest.approx(0.1)
    # E(0) - E(-100 cp) = 0.5 - 0.4090.
    assert mistake.loss == pytest.approx(0.0910, abs=1e-4)


def test_a_move_of_the_main_line_can_be_a_mistake():
    explorer, engine = Explorer(), Engine()
    explorer.add("c4", e5=1000)
    explorer.add("c4 e5", Nc3=1000)
    explorer.add("c4 e5 Nc3", f6=1000)
    engine.rate("c4", e5=-100)
    engine.rate("c4 e5 Nc3", f6=-100)

    repertoire = build(explorer, engine, split_move=2)

    variant = repertoire.variants[0]
    assert [move.san for move in variant.moves] == ["e5", "Nc3", "f6"]
    assert [(m.ply, m.move.san) for m in variant.mistakes] == [(0, "e5"), (2, "f6")]


def test_the_user_moves_are_not_mistakes_of_the_opponent():
    explorer, engine = Explorer(), Engine()
    explorer.add("c4", e5=1000)
    explorer.add("c4 e5", Nc3=600, g4=400)
    engine.rate("c4 e5", g4=-300)

    assert mistakes(explorer, engine) == ()


def test_the_punishing_line_is_the_engine_line_cut_to_six_plies():
    explorer, engine = Explorer(), Engine()
    explorer.add("c4", e5=900, b5=100)
    engine.rate("c4", b5=-300)
    engine.rate("c4 b5", cxb5=300)

    [mistake] = mistakes(explorer, engine)

    # The stand-in engine gives lines of eight plies.
    assert len(mistake.punishment) == 6
    assert mistake.punishment[0].san == "cxb5"
    assert mistake.punishment[0].fen == board_after("c4 b5 cxb5").fen()
    board = board_after("c4 b5")
    for move in mistake.punishment:
        assert board.san_and_push(board.parse_uci(move.uci)) == move.san
        assert board.fen() == move.fen


@pytest.mark.parametrize(
    ("best_reply", "only_move"),
    [
        # E(200 cp) - E(0) = 0.176 and E(100 cp) - E(0) = 0.091.
        (200, True),
        (100, False),
    ],
)
def test_only_one_good_reply_is_marked(best_reply, only_move):
    explorer, engine = Explorer(), Engine()
    explorer.add("c4", e5=900, b5=100)
    engine.rate("c4", b5=-300)
    engine.rate("c4 b5", cxb5=best_reply)

    [mistake] = mistakes(explorer, engine)

    assert mistake.only_move is only_move


def test_a_single_legal_reply_is_marked_as_the_only_move():
    explorer, engine = Explorer(), Engine()
    opening = Opening(id="odd", name="Debiut testowy", moves=["e3", "f5"], color="black")
    explorer.add("e3 f5", d4=900, Qh5=100)
    engine.rate("e3 f5", Qh5=-300)

    [mistake] = mistakes(explorer, engine, opening)

    assert (mistake.move.san, mistake.only_move) == ("Qh5+", True)
    assert mistake.punishment[0].san == "g6"


def test_a_punishing_line_can_be_a_mate():
    explorer, engine = Explorer(), Engine()
    # White to move walks into the mate that the opening moves allow.
    opening = Opening(id="odd", name="Debiut testowy", moves=["f3", "e5"], color="black")
    explorer.add("f3 e5", Nc3=900, g4=100)
    explorer.add("f3 e5 g4", Qh4=100)
    engine.rate("f3 e5", g4=Mate(-1))
    engine.rate("f3 e5 g4", Qh4=Mate(1))

    [mistake] = mistakes(explorer, engine, opening)

    assert [move.san for move in mistake.punishment] == ["Qh4#"]
    assert mistake.only_move is True


def test_mistakes_are_sorted_by_share_times_loss_and_only_five_are_kept():
    explorer, engine = Explorer(), Engine()
    explorer.add("c4", e5=4000, a6=1000, b6=800, c6=700, d6=600, f6=500, g6=400, h6=2000)
    # share * loss: a6 .10*.091=.0091, b6 .08*.176=.0141, c6 .07*.251=.0176,
    # d6 .06*.314=.0188, f6 .05*.363=.0182, g6 .04*.401=.0160, h6 .20*.055=.0110.
    engine.rate("c4", a6=-100, b6=-200, c6=-300, d6=-400, f6=-500, g6=-600, h6=-60)

    found = mistakes(explorer, engine, variant_count=1)

    products = {m.move.san: m.share * m.loss for m in found}
    assert list(products.values()) == sorted(products.values(), reverse=True)
    # a6 (.0091) and h6 (.0110) are the two smallest of seven.
    assert [m.move.san for m in found] == ["d6", "f6", "c6", "g6", "b6"]


def test_losses_are_measured_for_white_when_white_is_the_opponent():
    explorer, engine = Explorer(), Engine()
    explorer.add("e4 c6", d4=900, Ke2=100)
    # Scores of the side to move: bad for White.
    engine.rate("e4 c6", Ke2=-100)

    [mistake] = mistakes(explorer, engine, CARO_KANN)

    assert mistake.move.san == "Ke2"
    assert mistake.loss == pytest.approx(0.0910, abs=1e-4)


def test_the_target_position_counts_when_the_opponent_moves_in_it():
    explorer, engine = Explorer(), Engine()
    explorer.add("e4 c6", d4=1000)
    explorer.add("e4 c6 d4", d5=1000)
    explorer.add("e4 c6 d4 d5", e5=900, f3=100)
    engine.rate("e4 c6 d4 d5", f3=-100)

    repertoire = build(explorer, engine, CARO_KANN, split_move=2, target_move=2)

    variant = repertoire.variants[0]
    assert [move.san for move in variant.moves] == ["d4", "d5"]
    assert [(m.ply, m.move.san) for m in variant.mistakes] == [(2, "f3")]


def two_variants(explorer: Explorer, engine: Engine) -> None:
    """The first main line holds a mistake; the second one needs one more position."""
    explorer.add("c4", e5=600, c5=400)
    explorer.add("c4 e5", Nc3=1000)
    explorer.add("c4 e5 Nc3", Nc6=900, f6=100)
    explorer.add("c4 c5", Nc3=1000)
    explorer.add("c4 c5 Nc3", Nc6=1000)
    engine.rate("c4 e5 Nc3", f6=-100)


def test_mistakes_are_analysed_while_the_next_lines_wait_for_the_explorer():
    punished = threading.Event()
    waited = []

    class Slow(Explorer):
        def statistics(self, board, *, refresh=False):
            # Past the split move: only the second main line needs this position.
            if board.epd() == board_after("c4 c5 Nc3 Nc6").epd():
                waited.append(punished.wait(timeout=5))
            return super().statistics(board, refresh=refresh)

    class Reporting(Engine):
        def analyse(self, board, depth, lines):
            # Two lines are asked for only to judge the reply to a mistake.
            if lines == 2:
                punished.set()
            return super().analyse(board, depth, lines)

    explorer, engine = Slow(), Reporting()
    two_variants(explorer, engine)

    build(explorer, engine, split_move=2, target_move=3)

    assert waited == [True]


def test_a_failed_analysis_of_a_mistake_fails_the_build():
    class Crashing(Engine):
        def analyse(self, board, depth, lines):
            if lines == 2:
                raise EngineError("Silnik przerwał analizę.")
            return super().analyse(board, depth, lines)

    explorer, engine = Explorer(), Crashing()
    two_variants(explorer, engine)

    with pytest.raises(EngineError):
        build(explorer, engine, split_move=2, target_move=3)

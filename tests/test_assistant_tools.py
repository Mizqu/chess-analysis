"""The chess tools of the assistant, over an engine and an explorer built here."""

import asyncio
import json

import chess
import chess.engine
import pytest

from chess_analysis.assistant.events import LineMove, ShownLine
from chess_analysis.assistant.tools import chess_tools
from chess_analysis.config import load_config
from chess_analysis.engine import Analysis, EngineError, Line
from chess_analysis.explorer import (
    ExplorerOffline,
    MoveStatistics,
    OpeningName,
    PositionStatistics,
)

CARO_KANN = "rnbqkbnr/pp1ppppp/2p5/8/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
AFTER_D4 = "rnbqkbnr/pp1ppppp/2p5/8/3PP3/8/PPP2PPP/RNBQKBNR b KQkq - 0 2"
AFTER_D4_D5 = "rnbqkbnr/pp2pppp/2p5/3p4/3PP3/8/PPP2PPP/RNBQKBNR w KQkq - 0 3"
CASTLING = "4k3/8/8/8/8/8/8/4K2R w K - 0 1"
TOOL_NAMES = ["analyze_position", "opening_statistics", "show_line"]


class EngineSubstitute:
    def __init__(self, *lines: Line, error: Exception | None = None) -> None:
        self.requests: list[tuple[str, int, int]] = []
        self._analysis = Analysis(lines)
        self._error = error

    def analyse(self, board: chess.Board, depth: int, lines: int) -> Analysis:
        self.requests.append((board.fen(), depth, lines))
        if self._error is not None:
            raise self._error
        return self._analysis


class ExplorerSubstitute:
    def __init__(
        self, statistics: PositionStatistics | None = None, error: Exception | None = None
    ) -> None:
        self.requests: list[str] = []
        self._statistics = statistics
        self._error = error

    def statistics(self, board: chess.Board) -> PositionStatistics:
        self.requests.append(board.fen())
        if self._error is not None:
            raise self._error
        return self._statistics


def line(score: chess.engine.Score, *moves: str) -> Line:
    return Line(
        chess.engine.PovScore(score, chess.WHITE),
        tuple(chess.Move.from_uci(move) for move in moves),
    )


@pytest.fixture
def tools(config_data, write_config):
    """The tools over substitutes, with the lines that reached the board."""
    settings = load_config(write_config(config_data)).engine

    def make(engine=None, explorer=None):
        shown: list[ShownLine] = []
        made = chess_tools(
            engine or EngineSubstitute(),
            explorer or ExplorerSubstitute(),
            settings,
            shown.append,
        )
        return {tool.name: tool for tool in made}, shown

    return make


def call(tool, arguments: dict) -> tuple[str, bool]:
    reply = asyncio.run(tool.handler(arguments))
    assert [block["type"] for block in reply["content"]] == ["text"]
    return reply["content"][0]["text"], reply["is_error"]


def valid_arguments(name: str) -> dict:
    return {
        "analyze_position": {"fen": CARO_KANN, "depth": 12, "lines": 2},
        "opening_statistics": {"fen": CARO_KANN},
        "show_line": {"fen": CARO_KANN, "moves": ["d4", "d5"], "caption": "Centrum"},
    }[name]


def test_there_are_exactly_three_tools(tools):
    made, _ = tools()

    assert list(made) == TOOL_NAMES


@pytest.mark.parametrize("name", TOOL_NAMES)
def test_a_tool_declares_the_inputs_of_the_specification(tools, name):
    made, _ = tools()

    schema = made[name].input_schema

    fields = set(valid_arguments(name))
    assert schema["type"] == "object"
    assert set(schema["properties"]) == fields
    assert set(schema["required"]) == fields
    assert schema["additionalProperties"] is False


def test_the_analysis_tool_declares_the_allowed_ranges(tools):
    made, _ = tools()

    properties = made["analyze_position"].input_schema["properties"]

    assert (properties["depth"]["minimum"], properties["depth"]["maximum"]) == (8, 30)
    assert (properties["lines"]["minimum"], properties["lines"]["maximum"]) == (1, 10)


def test_analysis_gives_white_s_view_and_san_moves(tools):
    engine = EngineSubstitute(
        line(chess.engine.Cp(-25), "d7d5", "e4d5"), line(chess.engine.Mate(-3), "e7e5")
    )
    made, _ = tools(engine=engine)

    answer, failed = call(
        made["analyze_position"], {"fen": AFTER_D4, "depth": 12, "lines": 2}
    )

    assert not failed
    assert json.loads(answer) == {
        "fen": AFTER_D4,
        "depth": 12,
        "lines": [{"cp": -25, "moves": ["d5", "exd5"]}, {"mate": -3, "moves": ["e5"]}],
    }
    assert engine.requests == [(AFTER_D4, 12, 2)]


@pytest.mark.parametrize(
    "change",
    [{"depth": 7}, {"depth": 31}, {"lines": 0}, {"lines": 11}, {"threads": 1}],
)
def test_analysis_outside_the_allowed_input_never_reaches_the_engine(tools, change):
    engine = EngineSubstitute()
    made, _ = tools(engine=engine)

    _, failed = call(made["analyze_position"], valid_arguments("analyze_position") | change)

    assert failed
    assert engine.requests == []


def test_an_engine_failure_is_an_error_result(tools):
    made, _ = tools(engine=EngineSubstitute(error=EngineError("Silnik przerwał analizę")))

    answer, failed = call(made["analyze_position"], valid_arguments("analyze_position"))

    assert (answer, failed) == ("Silnik przerwał analizę", True)


def test_statistics_list_moves_shares_and_results(tools):
    statistics = PositionStatistics(
        white=50,
        draws=10,
        black=40,
        opening=OpeningName(eco="B10", name="Caro-Kann Defense"),
        moves=(
            MoveStatistics(
                uci="d2d4", san="d4", white=40, draws=5, black=30, opening=None
            ),
            MoveStatistics(
                uci="g1f3", san="Nf3", white=10, draws=5, black=10, opening=None
            ),
        ),
    )
    explorer = ExplorerSubstitute(statistics)
    made, _ = tools(explorer=explorer)

    answer, failed = call(made["opening_statistics"], {"fen": CARO_KANN})

    assert not failed
    assert json.loads(answer) == {
        "fen": CARO_KANN,
        "opening": "Caro-Kann Defense",
        "games": 100,
        "moves": [
            {
                "san": "d4",
                "uci": "d2d4",
                "share": 0.75,
                "games": 75,
                "white_wins": 40,
                "draws": 5,
                "black_wins": 30,
            },
            {
                "san": "Nf3",
                "uci": "g1f3",
                "share": 0.25,
                "games": 25,
                "white_wins": 10,
                "draws": 5,
                "black_wins": 10,
            },
        ],
    }
    assert explorer.requests == [CARO_KANN]


def test_an_explorer_failure_is_an_error_result(tools):
    explorer = ExplorerSubstitute(error=ExplorerOffline("Brak połączenia z explorerem"))
    made, _ = tools(explorer=explorer)

    answer, failed = call(made["opening_statistics"], {"fen": CARO_KANN})

    assert (answer, failed) == ("Brak połączenia z explorerem", True)


@pytest.mark.parametrize("moves", [["d4", "d5"], ["d2d4", "d7d5"], ["d2d4", "d5"]])
def test_a_legal_line_reaches_the_board(tools, moves):
    made, shown = tools()

    answer, failed = call(
        made["show_line"], {"fen": CARO_KANN, "moves": moves, "caption": "Centrum"}
    )

    assert not failed
    assert "2. d4 d5" in answer
    assert shown == [
        ShownLine(
            fen=CARO_KANN,
            moves=(
                LineMove("d2d4", "d4", AFTER_D4),
                LineMove("d7d5", "d5", AFTER_D4_D5),
            ),
            caption="Centrum",
        )
    ]


@pytest.mark.parametrize("castle", ["O-O", "e1g1", "e1h1"])
def test_castling_is_shown_as_the_king_s_move(tools, castle):
    made, shown = tools()

    call(made["show_line"], {"fen": CASTLING, "moves": [castle], "caption": "Roszada"})

    assert [(move.uci, move.san) for move in shown[0].moves] == [("e1g1", "O-O")]


@pytest.mark.parametrize(
    "illegal",
    ["d4", "Ke7", "e2e4", "0000", "--", "Nx", "", "2. d5"],
    ids=["taken", "blocked", "other side", "null uci", "null san", "text", "empty", "number"],
)
def test_an_illegal_line_does_not_reach_the_board(tools, illegal):
    made, shown = tools()

    answer, failed = call(
        made["show_line"], {"fen": CARO_KANN, "moves": ["d4", illegal], "caption": "Źle"}
    )

    assert failed
    assert f"{illegal!r} (półruch 2)" in answer
    assert AFTER_D4 in answer
    assert shown == []


@pytest.mark.parametrize("change", [{"moves": []}, {"caption": ""}, {"moves": "d4"}])
def test_a_line_without_moves_or_caption_is_refused(tools, change):
    made, shown = tools()

    _, failed = call(made["show_line"], valid_arguments("show_line") | change)

    assert failed
    assert shown == []


@pytest.mark.parametrize("name", TOOL_NAMES)
@pytest.mark.parametrize(
    "fen", ["not a position", "8/8/8/8/8/8/8/8 w - - 0 1"], ids=["text", "no kings"]
)
def test_a_bad_position_is_an_error_result(tools, name, fen):
    engine = EngineSubstitute()
    explorer = ExplorerSubstitute()
    made, shown = tools(engine=engine, explorer=explorer)

    answer, failed = call(made[name], valid_arguments(name) | {"fen": fen})

    assert failed
    assert "pozycja" in answer.lower()
    assert (engine.requests, explorer.requests, shown) == ([], [], [])

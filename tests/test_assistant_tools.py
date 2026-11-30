"""The chess tools of the assistant, over an engine and an explorer built here."""

import asyncio
import json
from pathlib import Path

import chess
import chess.engine
import pytest
from chess_com_substitute import USERNAME, archive_game
from repertoire_fakes import CARO_KANN as CARO_KANN_OPENING
from repertoire_fakes import ENGLISH as ENGLISH_OPENING
from repertoire_fakes import board_after
from repertoire_samples import mistake, repertoire, variant

from chess_analysis.assistant.events import LineMove, ShownLine
from chess_analysis.assistant.prompt import StudyContext
from chess_analysis.assistant.tools import chess_tools
from chess_analysis.config import load_config
from chess_analysis.engine import Analysis, EngineError, Line
from chess_analysis.explorer import (
    ExplorerOffline,
    MoveStatistics,
    OpeningName,
    PositionStatistics,
)
from chess_analysis.game_analysis.review import review_game
from chess_analysis.game_collection.analyses import GameAnalysis
from chess_analysis.game_collection.games import Game, select_games
from chess_analysis.repertoire.model import OwnPosition
from chess_analysis.repertoire.storage import RepertoireStore

RECORDED_ARCHIVE = Path(__file__).parent / "fixtures" / "chess_com" / "month_archive.json"
CARO_KANN = "rnbqkbnr/pp1ppppp/2p5/8/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
AFTER_D4 = "rnbqkbnr/pp1ppppp/2p5/8/3PP3/8/PPP2PPP/RNBQKBNR b KQkq - 0 2"
AFTER_D4_D5 = "rnbqkbnr/pp2pppp/2p5/3p4/3PP3/8/PPP2PPP/RNBQKBNR w KQkq - 0 3"
CASTLING = "4k3/8/8/8/8/8/8/4K2R w K - 0 1"
# Specification 4.12: exactly these.
TOOL_NAMES = [
    "get_study_context",
    "get_game_context",
    "analyze_position",
    "opening_statistics",
    "show_line",
]
# The tools that are asked about a position.
POSITION_TOOLS = ["analyze_position", "opening_statistics", "show_line"]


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

    def make(engine=None, explorer=None, context=None):
        shown: list[ShownLine] = []
        made = chess_tools(
            engine or EngineSubstitute(),
            explorer or ExplorerSubstitute(),
            settings,
            shown.append,
            lambda: context,
        )
        return {tool.name: tool for tool in made}, shown

    return make


def call(tool, arguments: dict) -> tuple[str, bool]:
    reply = asyncio.run(tool.handler(arguments))
    assert [block["type"] for block in reply["content"]] == ["text"]
    return reply["content"][0]["text"], reply["is_error"]


def valid_arguments(name: str) -> dict:
    return {
        "get_study_context": {},
        "get_game_context": {},
        "analyze_position": {"fen": CARO_KANN, "depth": 12, "lines": 2},
        "opening_statistics": {"fen": CARO_KANN},
        "show_line": {"fen": CARO_KANN, "moves": ["d4", "d5"], "caption": "Centrum"},
    }[name]


def test_there_are_exactly_five_tools(tools):
    made, _ = tools()

    assert list(made) == TOOL_NAMES


@pytest.mark.parametrize("name", TOOL_NAMES)
def test_a_tool_declares_the_inputs_of_the_specification(tools, name):
    made, _ = tools()

    schema = made[name].input_schema

    fields = set(valid_arguments(name))
    assert schema["type"] == "object"
    assert set(schema["properties"]) == fields
    # A tool without inputs has no list of required ones.
    assert set(schema.get("required", [])) == fields
    assert schema["additionalProperties"] is False


def test_the_analysis_tool_declares_the_allowed_ranges(tools):
    made, _ = tools()

    properties = made["analyze_position"].input_schema["properties"]

    assert (properties["depth"]["minimum"], properties["depth"]["maximum"]) == (8, 30)
    assert (properties["lines"]["minimum"], properties["lines"]["maximum"]) == (1, 10)


def study_context(**change) -> StudyContext:
    """Looking at a position of a Caro-Kann variant that has two mistakes."""
    mistakes = [
        mistake("e4 c6", "Qh5", "d5", share=0.04, loss=0.3, opening=CARO_KANN_OPENING),
        mistake(
            "e4 c6 d4 d5",
            "f3",
            "dxe4 fxe4",
            share=0.08,
            loss=0.09,
            opening=CARO_KANN_OPENING,
        ),
    ]
    advance = variant("Advance", "d4 d5", *mistakes, opening=CARO_KANN_OPENING, share=0.31)
    fields = {
        "board": chess.Board(AFTER_D4),
        "opening": CARO_KANN_OPENING,
        "variant": advance,
    }
    return StudyContext(**(fields | change))


def test_the_study_context_describes_the_position_and_the_variant(tools):
    made, _ = tools(context=study_context())

    answer, failed = call(made["get_study_context"], {})

    assert not failed
    assert json.loads(answer) == {
        "position": {"fen": AFTER_D4, "side_to_move": "black"},
        "opening": {"name": "Obrona Caro-Kann", "user_color": "black"},
        "variant": {
            "name": "Advance",
            "share": 0.31,
            "low_data": False,
            "main_line": {
                "start_fen": CARO_KANN,
                "moves": [
                    {"san": "d4", "fen": AFTER_D4},
                    {"san": "d5", "fen": AFTER_D4_D5},
                ],
            },
            "mistakes": [
                {
                    "fen": CARO_KANN,
                    "move": "Qh5",
                    "share": 0.04,
                    "loss": 0.3,
                    "only_move": False,
                    "punishment": ["d5"],
                },
                {
                    "fen": AFTER_D4_D5,
                    "move": "f3",
                    "share": 0.08,
                    "loss": 0.09,
                    "only_move": False,
                    "punishment": ["dxe4", "fxe4"],
                },
            ],
        },
    }


@pytest.mark.parametrize(
    ("change", "opening"),
    [
        ({"variant": None}, {"name": "Obrona Caro-Kann", "user_color": "black"}),
        ({"variant": None, "opening": None}, None),
    ],
    ids=["no variant", "no opening"],
)
def test_the_study_context_outside_a_variant(tools, change, opening):
    made, _ = tools(context=study_context(**change))

    answer, failed = call(made["get_study_context"], {})

    assert not failed
    assert json.loads(answer) == {
        "position": {"fen": AFTER_D4, "side_to_move": "black"},
        "opening": opening,
        "variant": None,
    }


@pytest.mark.parametrize(
    ("context", "arguments"),
    [(None, {}), (study_context(), {"fen": CARO_KANN})],
    ids=["no question", "an input"],
)
def test_the_study_context_cannot_be_asked_otherwise(tools, context, arguments):
    made, _ = tools(context=context)

    _, failed = call(made["get_study_context"], arguments)

    assert failed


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


@pytest.mark.parametrize("name", POSITION_TOOLS)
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


# 1.c4 e5 2.Nc3 a6: the opponent leaves the line 1.c4 e5 2.Nc3 Nf6 of the repertoire.
GAME_PGN = (
    "1. c4 {[%clk 0:02:59]} 1... e5 {[%clk 0:02:58]} 2. Nc3 {[%clk 0:02:55.5]} "
    "2... a6 {[%clk 0:02:50]} *"
)
# Category and loss of the four moves.
JUDGED = [("book", 0.0), ("book", 0.0), ("best", 0.0), ("inaccuracy", 0.07654321)]


def after(line: str) -> str:
    return board_after(line).fen()


def collected(pgn: str = GAME_PGN, color: str = "white", opening_id="english") -> Game:
    """A lost game of the collection that waits for its analysis."""
    entry = archive_game(1, color=color, result="loss") | {"pgn": pgn}
    [game] = select_games([entry], USERNAME).games
    return game.model_copy(update={"opening_id": opening_id})


def analysed(game: Game, judged=JUDGED, best: str = "g1f3") -> Game:
    """`game` with a ready analysis; `best` is the best move after its last one."""
    moves = [
        {"uci": "a2a3", "category": category, "loss": loss, "clock": None}
        for category, loss in judged
    ]
    positions = [{"cp": 0, "mate": None, "best": "e2e4"}] * len(judged)
    positions.append({"cp": 40, "mate": None, "best": best})
    analysis = GameAnalysis.model_validate(
        {
            "state": "ready",
            "depth": 16,
            "moves": moves,
            "positions": positions,
            "book_unknown": True,
        }
    )
    return game.model_copy(update={"analysis": analysis})


@pytest.fixture
def repertoires(tmp_path) -> RepertoireStore:
    """An English repertoire with the line 1.c4 e5 2.Nc3 Nf6."""
    line = variant("a", "e5 Nc3 Nf6")
    own = OwnPosition(
        ply=1,
        recommended={"uci": "b1c3", "san": "Nc3"},
        out_of_practice=False,
        chosen=None,
        loss=0.0,
        warning=False,
        candidates=(),
    )
    store = RepertoireStore(tmp_path / "data")
    store.save(repertoire(line.model_copy(update={"own_positions": (own,)})))
    return store


@pytest.fixture
def game_context(tools, repertoires):
    """What `get_game_context` answers to a question about `game` at the position `fen`."""
    openings = {opening.id: opening for opening in (ENGLISH_OPENING, CARO_KANN_OPENING)}

    def ask(game: Game, fen: str = chess.STARTING_FEN) -> str:
        reviewed = review_game(game, game.summary(), openings, repertoires)
        context = StudyContext(
            chess.Board(fen), openings.get(game.opening_id), None, game=reviewed
        )
        made, _ = tools(context=context)
        answer, failed = call(made["get_game_context"], {})
        assert not failed, answer
        return answer

    return ask


def test_the_game_context_tells_what_the_review_shows(game_context):
    answer = game_context(analysed(collected()), after("c4 e5 Nc3"))

    def moved(ply, move, by, before, category, loss, clock) -> dict:
        return {
            "ply": ply,
            "move": move,
            "by": by,
            "fen_before": after(before),
            "category": category,
            "loss": loss,
            "clock": clock,
        }

    # The whole answer: nothing that names a player has a place in it.
    assert json.loads(answer) == {
        "players": {
            "white": {"rating": 1000, "is_user": True},
            "black": {"rating": 1100, "is_user": False},
        },
        "tempo": {"time_class": "blitz", "time_control": "180", "rated": True},
        "result": {"user": "loss", "white": "resigned", "black": "win"},
        "opening": {"name": "Partia angielska", "user_color": "white"},
        "analysis": {"state": "ready", "depth": 16, "book_unknown": True},
        "moves": [
            moved(1, "1.c4", "user", "", "book", 0.0, 179.0),
            moved(2, "1...e5", "opponent", "c4", "book", 0.0, 178.0),
            moved(3, "2.Nc3", "user", "c4 e5", "best", 0.0, 175.5),
            moved(4, "2...a6", "opponent", "c4 e5 Nc3", "inaccuracy", 0.0765, 170.0),
        ],
        "final_fen": after("c4 e5 Nc3 a6"),
        "current": {
            "fen": after("c4 e5 Nc3"),
            "in_game": True,
            "ply": 3,
            "move": "2.Nc3",
        },
        "departure": {
            "kind": "opponent_move",
            "ply": 4,
            "move": "2...a6",
            "reply": {
                "source": "analysis",
                "fen": after("c4 e5 Nc3 a6"),
                "moves": ["Nf3"],
            },
        },
    }


@pytest.mark.parametrize(
    ("shown", "expected"),
    [
        ("", {"in_game": True, "ply": 0, "move": None}),
        ("c4 e5 Nc3 a6", {"in_game": True, "ply": 4, "move": "2...a6"}),
        ("c4 e5 Nf3", {"in_game": False, "ply": None, "move": None}),
    ],
    ids=["initial position", "last position", "outside the game"],
)
def test_the_current_move_leads_to_the_displayed_position(game_context, shown, expected):
    answer = json.loads(game_context(collected(), after(shown)))

    assert answer["current"] == {"fen": after(shown)} | expected


@pytest.mark.parametrize(
    ("pgn", "expected"),
    [
        (
            "1. c4 e5 2. Nf3 Nc6 *",
            {"kind": "own_move", "ply": 3, "move": "2.Nf3", "repertoire_move": "Nc3"},
        ),
        ("1. c4 e5 2. Nc3 Nf6 3. g3 *", {"kind": "followed", "move_number": 2}),
        # Without an analysis there is no answer to the opponent's move to tell.
        (
            "1. c4 e5 2. Nc3 a6 *",
            {"kind": "opponent_move", "ply": 4, "move": "2...a6", "reply": None},
        ),
    ],
    ids=["own move", "followed", "opponent without a reply"],
)
def test_the_game_context_tells_where_the_game_leaves_the_repertoire(
    game_context, pgn, expected
):
    answer = json.loads(game_context(collected(pgn)))

    assert answer["departure"] == expected


def test_a_game_that_waits_for_its_analysis_is_told_without_a_judgement(game_context):
    answer = json.loads(game_context(collected()))

    assert answer["analysis"] == {"state": "queued", "depth": None, "book_unknown": False}
    assert [move["move"] for move in answer["moves"]] == ["1.c4", "1...e5", "2.Nc3", "2...a6"]
    assert {(move["category"], move["loss"]) for move in answer["moves"]} == {(None, None)}


def test_a_game_outside_the_repertoire_has_no_opening_and_no_departure(game_context):
    answer = json.loads(game_context(collected("1. e4 e5 *", opening_id=None)))

    assert (answer["opening"], answer["departure"]) == (None, None)


def test_a_recorded_game_is_told_without_the_names_of_its_players(game_context):
    recorded = json.loads(RECORDED_ARCHIVE.read_text(encoding="utf-8"))["body"]["games"]
    game = select_games(recorded[:1], USERNAME).games[0]

    answer = game_context(game)

    told = json.loads(answer)
    assert set(told) == {
        "players",
        "tempo",
        "result",
        "opening",
        "analysis",
        "moves",
        "final_fen",
        "current",
        "departure",
    }
    assert told["players"] == {
        "white": {"rating": 1056, "is_user": False},
        "black": {"rating": 1034, "is_user": True},
    }
    assert told["tempo"] == {"time_class": "rapid", "time_control": "600", "rated": True}
    assert told["result"] == {"user": "loss", "white": "win", "black": "resigned"}
    assert {frozenset(move) for move in told["moves"]} == {
        frozenset({"ply", "move", "by", "fen_before", "category", "loss", "clock"})
    }
    assert [(move["move"], move["by"], move["clock"]) for move in told["moves"][:3]] == [
        ("1.e4", "opponent", 595.6),
        ("1...e6", "user", 597.6),
        ("2.Qf3", "opponent", 594.8),
    ]
    assert len(told["moves"]) == 131
    # The record of the game names both players, and so does the address of each.
    assert "opponent-1" in game.pgn
    assert "opponent-1" not in answer
    assert USERNAME.casefold() not in answer.casefold()


@pytest.mark.parametrize(
    "context", [None, study_context()], ids=["no question", "a repertoire question"]
)
def test_there_is_no_game_context_outside_a_conversation_about_a_game(tools, context):
    made, _ = tools(context=context)

    answer, failed = call(made["get_game_context"], {})

    assert failed
    assert "nie dotyczy partii" in answer

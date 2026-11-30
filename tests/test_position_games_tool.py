"""Claude's tool that finds the user's games with the displayed position
(position games specification 4.6), over the real search of games built here.
"""

import asyncio
import dataclasses
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import chess
import pytest
from chess_com_substitute import USERNAME, archive_game
from repertoire_fakes import CARO_KANN, ENGLISH

from chess_analysis.assistant.prompt import StudyContext
from chess_analysis.assistant.tools import position_games_tool
from chess_analysis.game_analysis.review import review_game
from chess_analysis.game_collection.games import Game, select_games
from chess_analysis.game_collection.storage import GameStore
from chess_analysis.position_search import PositionSearch, SearchResult
from chess_analysis.repertoire.storage import RepertoireStore
from chess_analysis.settings import EngineSettings, PositionSearchSettings, SettingsStore

RECORDED_ARCHIVE = Path(__file__).parent / "fixtures" / "chess_com" / "month_archive.json"
NOW = datetime(2026, 11, 30, 12, tzinfo=UTC)
# The months that the search of these tests says it may still lack games of.
LACKING = ("2026-10", "2026-11")
NOTHING = {"wins": 0, "draws": 0, "losses": 0}


def fen_after(moves: str) -> str:
    """The FEN after SAN moves from the initial position."""
    board = chess.Board()
    for san in moves.split():
        board.push_san(san)
    return board.fen()


def game(
    number: int,
    moves: str,
    *,
    ended: datetime | None = None,
    categories: list[str] | None = None,
    **facts,
) -> Game:
    """A game of SAN moves, as given, that ended `number` days before now unless said.

    An illegal move makes the rest of its record unreadable. With `categories`, one
    for each move, its analysis is ready.
    """
    ended = ended or NOW - timedelta(days=number)
    pgn = " ".join(
        f"{index // 2 + 1}. {san}" if index % 2 == 0 else san
        for index, san in enumerate(moves.split())
    )
    entry = archive_game(number, ended=ended, **facts) | {"pgn": f"{pgn} *"}
    [collected] = select_games([entry], USERNAME).games
    if categories is None:
        return collected
    analysis = {
        "state": "ready",
        "depth": 16,
        "moves": [
            {"uci": "e2e4", "category": category, "loss": 0, "clock": None}
            for category in categories
        ],
        "positions": [{"cp": 0, "mate": None, "best": None}] * (len(categories) + 1),
    }
    return Game.model_validate(collected.model_dump() | {"analysis": analysis})


class SearchWithLackingMonths(PositionSearch):
    """The real search, which reports `LACKING` whatever is known about the months."""

    def find(self, *args, **options) -> SearchResult:
        found = super().find(*args, **options)
        return dataclasses.replace(found, missing_months=LACKING)


@pytest.fixture
def data_dir(tmp_path) -> Path:
    return tmp_path / "data"


@pytest.fixture
def store(data_dir) -> GameStore:
    return GameStore(data_dir)


@pytest.fixture
def settings(data_dir) -> SettingsStore:
    return SettingsStore(
        data_dir,
        engine=EngineSettings(lines=3, depth=20),
        position_search=PositionSearchSettings(days=30, max_move=15),
    )


@pytest.fixture
def asked(store, settings):
    """The tool, as it answers a question about `context`."""
    search = SearchWithLackingMonths(store, settings, now=lambda: NOW)

    def make(context: StudyContext | None):
        return position_games_tool(search, lambda: context)

    return make


def call(tool, arguments: dict | None = None) -> tuple[str, bool]:
    reply = asyncio.run(tool.handler(arguments or {}))
    assert [block["type"] for block in reply["content"]] == ["text"]
    return reply["content"][0]["text"], reply["is_error"]


def told(tool) -> dict:
    answer, failed = call(tool)
    assert not failed, answer
    return json.loads(answer)


def studied(moves: str, opening=ENGLISH) -> StudyContext:
    """Looking at the position after `moves` while studying `opening`."""
    return StudyContext(chess.Board(fen_after(moves)), opening, None)


def reviewed(shown: str, game: Game, data_dir: Path) -> StudyContext:
    """Looking at the position after `shown` while reviewing `game`, of no opening."""
    review = review_game(game, game.summary(), {}, RepertoireStore(data_dir))
    return StudyContext(chess.Board(fen_after(shown)), None, None, game=review)


def moved(result: dict) -> list[tuple[str, str | None]]:
    """The date and the next move of each found game: enough to tell them apart."""
    return [(entry["date"], entry["next_move"]) for entry in result["games"]]


def test_the_tool_has_no_input(asked):
    tool = asked(studied("c4"))

    assert tool.name == "find_position_games"
    assert tool.input_schema["type"] == "object"
    assert tool.input_schema["properties"] == {}
    assert tool.input_schema["additionalProperties"] is False


@pytest.mark.parametrize(
    "arguments", [{"fen": fen_after("c4")}, {"color": "black"}, {"days": 90}]
)
def test_claude_cannot_choose_what_is_searched(asked, arguments):
    _, failed = call(asked(studied("c4")), arguments)

    assert failed


def test_the_result_holds_exactly_what_the_specification_names(asked, store):
    store.add(
        [
            game(
                1,
                "c4 e5 Nc3 Nf6",
                # Already the next day in the time zones east of UTC.
                ended=datetime(2026, 11, 28, 23, 30, tzinfo=UTC),
                time_class="rapid",
                categories=["book", "book", "inaccuracy", "good"],
            ),
            game(3, "c4 e5", result="loss", categories=["book", "book"]),
            # Reaches the position at its sixth ply, and has no analysis.
            game(4, "Nf3 Nf6 Ng1 Ng8 c4 e5 g3", result="draw", time_class="bullet"),
            # Its record cannot be read beyond the position.
            game(5, "c4 e5 Ke3", result="loss", time_class="daily"),
            game(6, "e4 e5"),
        ]
    )

    def found(date, result, time_class, move_number, next_move, category, ended) -> dict:
        return {
            "date": date,
            "result": result,
            "time_class": time_class,
            "move_number": move_number,
            "next_move": next_move,
            "next_move_category": category,
            "ended": ended,
        }

    # The whole answer: nothing that names an opponent has a place in it.
    assert told(asked(studied("c4 e5"))) == {
        "fen": fen_after("c4 e5"),
        "settings": {"days": 30, "max_move": 15},
        "state": "searched",
        "missing_months": ["2026-10", "2026-11"],
        "record": {"wins": 1, "draws": 1, "losses": 2},
        "games": [
            found("2026-11-28", "win", "rapid", 1, "Nc3", "inaccuracy", False),
            found("2026-11-27", "loss", "blitz", 1, None, None, True),
            found("2026-11-26", "draw", "bullet", 3, "g3", None, False),
            found("2026-11-25", "loss", "daily", 1, None, None, False),
        ],
    }


@pytest.mark.parametrize(
    ("opening", "next_move"),
    [(ENGLISH, "Nc3"), (CARO_KANN, "g3")],
    ids=["white opening", "black opening"],
)
def test_the_colour_of_the_opening_chooses_the_games(asked, store, opening, next_move):
    store.add(
        [
            game(1, "c4 e5 Nc3", color="white"),
            game(2, "c4 e5 g3", color="black"),
        ]
    )

    result = told(asked(studied("c4 e5", opening)))

    assert [entry["next_move"] for entry in result["games"]] == [next_move]


@pytest.mark.parametrize("color", ["white", "black"])
def test_a_reviewed_game_gives_the_colour_and_is_left_out(
    asked, store, data_dir, color
):
    other = "black" if color == "white" else "white"
    shown = game(1, "c4 e5 Nc3", color=color)
    store.add(
        [
            shown,
            game(2, "c4 e5 g3", color=color, result="loss"),
            game(3, "c4 e5 Nf3", color=other),
        ]
    )

    result = told(asked(reviewed("c4 e5", shown, data_dir)))

    assert moved(result) == [("2026-11-28", "g3")]
    assert result["record"] == {"wins": 0, "draws": 0, "losses": 1}


@pytest.mark.parametrize(
    "context",
    [None, StudyContext(chess.Board(fen_after("c4")), None, None)],
    ids=["no question", "no opening and no game"],
)
def test_without_a_colour_the_tool_answers_with_an_error(asked, store, context):
    store.add([game(1, "c4 e5")])

    _, failed = call(asked(context))

    assert failed


def test_the_initial_position_is_not_searched(asked, store):
    store.add([game(1, "c4 e5")])

    result = told(asked(studied("")))

    assert (result["state"], result["record"], result["games"]) == (
        "initial_position",
        NOTHING,
        [],
    )


@pytest.mark.parametrize(
    ("shown", "state", "found"),
    [("c4 e5", "searched", 1), ("c4 e5 Nc3", "out_of_range", 0)],
    ids=["the last move", "beyond it"],
)
def test_a_position_beyond_the_chosen_move_is_not_searched(
    asked, store, settings, shown, state, found
):
    store.add([game(1, "c4 e5 Nc3")])
    settings.set_position_search(PositionSearchSettings(days=30, max_move=1))

    result = told(asked(studied(shown)))

    assert result["settings"] == {"days": 30, "max_move": 1}
    assert (result["state"], len(result["games"])) == (state, found)


def test_the_saved_days_are_those_of_the_search(asked, store, settings):
    store.add([game(1, "c4 e5 Nc3"), game(8, "c4 e5 g3")])
    tool = asked(studied("c4 e5"))
    assert len(told(tool)["games"]) == 2

    # Chosen after the tool was made, as on the page during a conversation.
    settings.set_position_search(PositionSearchSettings(days=7, max_move=15))
    result = told(tool)

    assert result["settings"] == {"days": 7, "max_move": 15}
    assert moved(result) == [("2026-11-29", "Nc3")]


def test_no_games_give_an_empty_searched_result(asked):
    result = told(asked(studied("c4")))

    assert (result["state"], result["record"], result["games"]) == ("searched", NOTHING, [])


def test_settings_that_cannot_be_read_are_an_error_result(asked, data_dir):
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "settings.json").write_text("not JSON", encoding="utf-8")

    answer, failed = call(asked(studied("c4")))

    assert failed
    assert "settings.json" in answer


def test_a_recorded_game_is_found_without_anything_of_its_players(data_dir, settings):
    recorded = json.loads(RECORDED_ARCHIVE.read_text(encoding="utf-8"))["body"]["games"]
    [played] = select_games(recorded[:1], USERNAME).games
    store = GameStore(data_dir)
    store.add([played])
    ended = datetime.fromtimestamp(played.end_time, UTC)
    search = PositionSearch(store, settings, now=lambda: ended + timedelta(days=1))
    context = studied("e4", CARO_KANN)

    answer, failed = call(position_games_tool(search, lambda: context))

    assert not failed, answer
    [entry] = json.loads(answer)["games"]
    assert entry == {
        "date": ended.date().isoformat(),
        "result": "loss",
        "time_class": "rapid",
        "move_number": 1,
        "next_move": "e6",
        "next_move_category": None,
        "ended": False,
    }
    # The record of the game names both players, and so does its address.
    assert played.white.username in played.pgn
    for secret in (played.white.username, USERNAME, played.url, played.uuid):
        assert secret.casefold() not in answer.casefold()

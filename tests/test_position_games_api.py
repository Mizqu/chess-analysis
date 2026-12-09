"""The search of the collected games for a position (position games specification 4.1, 6.1)."""

from datetime import UTC, datetime, timedelta, timezone

import chess
import httpx
import pytest
from chess_com_substitute import USERNAME, ChessComSubstitute, archive_game
from fastapi import FastAPI
from fastapi.testclient import TestClient

from chess_analysis.chess_com import ChessCom, Month
from chess_analysis.config import ChessComConfig, load_config
from chess_analysis.game_collection.events import GameFeed
from chess_analysis.game_collection.games import Game, select_games
from chess_analysis.game_collection.storage import GameStore
from chess_analysis.game_collection.synchronization import Synchronization
from chess_analysis.position_search import PositionSearch
from chess_analysis.settings import (
    EngineSettings,
    HistoryReanalysisSettings,
    PositionSearchSettings,
    SettingsStore,
)
from chess_analysis.web.app import create_app
from chess_analysis.web.position_games import position_games_router

OWN_ADDRESS = "http://127.0.0.1:8765"
NOW = datetime.now(UTC)
# Knights out and back: the position after the first four plies is the initial one.
SHUFFLE = "Nf3 Nf6 Ng1 Ng8"
NOTHING = {"wins": 0, "draws": 0, "losses": 0}


def fen_after(moves: str) -> str:
    """The FEN after SAN moves from the initial position."""
    board = chess.Board()
    for san in moves.split():
        board.push_san(san)
    return board.fen()


def record_of(moves: str) -> str:
    """The PGN of a game of SAN moves, as given: an illegal one makes it unreadable."""
    text = ""
    for index, san in enumerate(moves.split()):
        if index % 2 == 0:
            text += f"{index // 2 + 1}. "
        text += f"{san} "
    return text + "*"


def game(
    number: int,
    moves: str,
    *,
    ended: datetime | None = None,
    categories: list[str] | None = None,
    **facts,
) -> Game:
    """A collected game that ended at `ended`, by default `number` hours ago.

    With `categories`, one for each move, its analysis is ready.
    """
    ended = ended or NOW - timedelta(hours=number)
    entry = archive_game(number, ended=ended, **facts) | {"pgn": record_of(moves)}
    collected = select_games([entry], USERNAME).games[0]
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


def uuid_of(number: int) -> str:
    return archive_game(number)["uuid"]


@pytest.fixture
def store(tmp_path) -> GameStore:
    return GameStore(tmp_path / "data")


@pytest.fixture
def substitute() -> ChessComSubstitute:
    return ChessComSubstitute()


@pytest.fixture
def client(config_data, write_config, substitute) -> TestClient:
    """The application without its background work."""
    app = create_app(
        load_config(write_config(config_data)),
        chess_com_transport=httpx.MockTransport(substitute),
    )
    return TestClient(app, base_url=OWN_ADDRESS)


def earlier_months_back(days: int) -> list[str]:
    """The months before the current one that the last `days` days overlap, oldest
    first. While none of them has been fetched a day after its end, all of them are
    missing.
    """
    months = {f"{NOW - timedelta(days=back):%Y-%m}" for back in range(days + 1)}
    return sorted(months - {f"{NOW:%Y-%m}"})


def search(client: TestClient, moves: str, color: str = "white", **params) -> dict:
    response = client.get(
        "/api/position-games", params={"fen": fen_after(moves), "color": color, **params}
    )
    assert response.status_code == 200, response.text
    return response.json()


def found(result: dict) -> list[tuple[str, int]]:
    return [(entry["uuid"], entry["ply"]) for entry in result["games"]]


def choose(client: TestClient, days: int = 30, max_move: int = 15) -> None:
    response = client.put(
        "/api/settings/position-search", json={"days": days, "max_move": max_move}
    )
    assert response.status_code == 200, response.text


def test_a_found_game_is_described(client, store):
    played = game(
        1,
        "c4 e5 Nc3 Nf6",
        time_class="rapid",
        categories=["book", "book", "inaccuracy", "good"],
    )
    store.add([played])

    assert search(client, "c4 e5") == {
        "state": "searched",
        "days": 30,
        "max_move": 15,
        "missing_months": earlier_months_back(30),
        "record": {"wins": 1, "draws": 0, "losses": 0},
        "games": [
            {
                "uuid": uuid_of(1),
                "end_time": played.end_time,
                "time_class": "rapid",
                "opponent": {"username": "opponent-1", "rating": 1100},
                "result": "win",
                "ply": 2,
                "move_number": 1,
                "next_move": {"san": "Nc3", "category": "inaccuracy"},
                "ended": False,
            }
        ],
    }


def test_the_opponent_is_the_other_player_of_a_game_with_black(client, store):
    store.add([game(1, "c4 e5", color="black")])

    [entry] = search(client, "c4", color="black")["games"]

    assert entry["opponent"] == {"username": "opponent-1", "rating": 1100}


@pytest.mark.parametrize(
    ("moves", "ply", "move_number"),
    [("c4", 1, 1), ("c4 e5", 2, 1), ("c4 e5 Nc3", 3, 2), ("c4 e5 Nc3 Nf6", 4, 2)],
)
def test_the_move_number_is_the_one_of_the_matched_ply(
    moves, ply, move_number, client, store
):
    store.add([game(1, "c4 e5 Nc3 Nf6 g3")])

    [entry] = search(client, moves)["games"]

    assert (entry["ply"], entry["move_number"]) == (ply, move_number)


def test_another_order_of_moves_finds_the_game(client, store):
    store.add([game(1, "Nf3 e5 c4 Nc6"), game(2, "c4 e5 Nf3"), game(3, "c4 e5 Nc3")])

    result = search(client, "c4 e5 Nf3")

    assert found(result) == [(uuid_of(1), 3), (uuid_of(2), 3)]


def test_only_the_games_of_the_colour_of_the_board_are_found(client, store):
    store.add([game(1, "c4 e5", color="white"), game(2, "c4 e5", color="black")])

    assert found(search(client, "c4", color="white")) == [(uuid_of(1), 1)]
    assert found(search(client, "c4", color="black")) == [(uuid_of(2), 1)]


def test_games_come_newest_first_with_their_record(client, store):
    store.add(
        [
            game(3, "c4 e5", result="loss", time_class="bullet"),
            game(1, "c4 c5", result="win", time_class="daily"),
            game(4, "c4 e6", result="draw"),
            game(2, "c4 g6", result="loss"),
            # Not found, so not counted.
            game(5, "e4 e5", result="win"),
        ]
    )

    result = search(client, "c4")

    assert [entry["uuid"] for entry in result["games"]] == [uuid_of(n) for n in (1, 2, 3, 4)]
    assert result["record"] == {"wins": 1, "draws": 1, "losses": 2}


def test_games_that_ended_before_the_days_back_are_left_out(client, store):
    boundary, minute = timedelta(days=7), timedelta(minutes=1)
    # The application counts the days back from its own clock, so the time is taken
    # here: `NOW` is as old as the run of the tests so far.
    now = datetime.now(UTC)
    store.add(
        [
            game(1, "c4 e5", ended=now - boundary + minute),
            game(2, "c4 e5", ended=now - boundary - minute),
        ]
    )
    choose(client, days=7)

    result = search(client, "c4")

    assert (result["days"], found(result)) == (7, [(uuid_of(1), 1)])

    choose(client, days=8)

    assert found(search(client, "c4")) == [(uuid_of(1), 1), (uuid_of(2), 1)]


@pytest.mark.parametrize(
    ("now", "days"),
    [
        (datetime(2026, 11, 30, 12, tzinfo=UTC), 30),
        # The widest range, which here starts with the first second of a month, so a
        # second earlier is in the file of another month.
        (datetime(2027, 3, 1, tzinfo=UTC), 90),
    ],
)
@pytest.mark.parametrize(("seconds_after", "included"), [(-1, False), (0, True), (1, True)])
def test_the_range_starts_exactly_the_days_back(
    now, days, seconds_after, included, store, tmp_path
):
    ended = now - timedelta(days=days) + timedelta(seconds=seconds_after)
    store.add([game(1, "c4 e5", ended=ended)])
    settings = SettingsStore(
        tmp_path / "data",
        engine=EngineSettings(lines=3, depth=20),
        position_search=PositionSearchSettings(days=days, max_move=15),
        history_reanalysis=HistoryReanalysisSettings(enabled=True),
    )
    positions = PositionSearch(
        store, settings, now=lambda: now, incomplete_months=lambda since, until: ()
    )

    result = positions.find(chess.Board(fen_after("c4")), "white")

    assert [match.game.uuid for match in result.games] == ([uuid_of(1)] if included else [])


@pytest.mark.parametrize(
    ("max_move", "numbers"),
    [
        # The first game reaches the position at ply 1, the second at ply 5.
        (1, [1]),
        (2, [1]),
        (3, [1, 2]),
    ],
)
def test_a_game_is_searched_up_to_the_black_move_of_the_move_number(
    max_move, numbers, client, store
):
    store.add([game(1, "e4 c5"), game(2, f"{SHUFFLE} e4 c5")])
    choose(client, max_move=max_move)

    result = search(client, "e4")

    assert [entry["uuid"] for entry in result["games"]] == [uuid_of(n) for n in numbers]


def test_the_position_after_the_last_searched_ply_is_found(client, store):
    store.add([game(1, "c4 e5 Nc3 Nf6 g3")])
    choose(client, max_move=2)

    result = search(client, "c4 e5 Nc3 Nf6")

    assert (result["state"], found(result)) == ("searched", [(uuid_of(1), 4)])


def test_a_position_beyond_the_move_number_is_out_of_range(client, store):
    store.add([game(1, "c4 e5 Nc3 Nf6 g3 d5")])
    choose(client, max_move=2)

    assert search(client, "c4 e5 Nc3 Nf6 g3") == {
        "state": "out_of_range",
        "days": 30,
        "max_move": 2,
        "missing_months": earlier_months_back(30),
        "record": NOTHING,
        "games": [],
    }


def test_the_deepest_searched_ply_is_the_fortieth(client, store):
    # Nineteen and a half moves of shuffling, then the position at ply 40.
    moves = " ".join([SHUFFLE] * 9) + " e4 e5 Nf3 Nc6 Bb5 a6"
    store.add([game(1, moves)])
    choose(client, max_move=20)
    played = moves.split()

    assert found(search(client, " ".join(played[:40]))) == [(uuid_of(1), 40)]
    assert search(client, " ".join(played[:41]))["state"] == "out_of_range"


def test_the_initial_position_is_not_searched(client, store):
    # The game comes back to it.
    store.add([game(1, f"{SHUFFLE} e4")])

    # The same position, whatever the counters of the moves say.
    for moves in ("", SHUFFLE):
        assert search(client, moves) == {
            "state": "initial_position",
            "days": 30,
            "max_move": 15,
            "missing_months": earlier_months_back(30),
            "record": NOTHING,
            "games": [],
        }


def test_a_game_is_found_once_at_its_first_matching_ply(client, store):
    # The position after 1.e4 e5 comes again at ply 6.
    store.add([game(1, "e4 e5 Nf3 Nc6 Ng1 Nb8 Bc4")])

    result = search(client, "e4 e5")

    assert found(result) == [(uuid_of(1), 2)]
    assert result["games"][0]["next_move"]["san"] == "Nf3"
    assert result["record"] == {"wins": 1, "draws": 0, "losses": 0}


def test_a_game_without_an_analysis_has_a_next_move_without_a_category(client, store):
    store.add([game(1, "c4 e5")])

    [entry] = search(client, "c4")["games"]

    assert entry["next_move"] == {"san": "e5", "category": None}


@pytest.mark.parametrize("state", ["failed", "skipped"])
def test_an_analysis_that_is_not_ready_gives_no_category(state, client, store):
    analysed = game(1, "c4 e5").model_dump() | {"analysis": {"state": state}}
    store.add([Game.model_validate(analysed)])

    [entry] = search(client, "c4")["games"]

    assert entry["next_move"] == {"san": "e5", "category": None}


def test_the_next_move_is_given_also_beyond_the_searched_plies(client, store):
    store.add([game(1, "c4 e5 Nc3", categories=["book", "good", "mistake"])])
    choose(client, max_move=1)

    [entry] = search(client, "c4 e5")["games"]

    assert entry["next_move"] == {"san": "Nc3", "category": "mistake"}


@pytest.mark.parametrize("moves", ["c4", "c4 e5 Nc3"])
def test_a_game_that_ended_on_the_position_says_so(moves, client, store):
    store.add([game(1, moves)])

    [entry] = search(client, moves)["games"]

    assert (entry["next_move"], entry["ended"]) == (None, True)


def test_a_record_that_cannot_be_read_further_gives_neither_a_move_nor_an_end(
    client, store
):
    # The king cannot go to e5.
    store.add([game(1, "e4 e5 Ke5 Nc6")])

    [before] = search(client, "e4")["games"]
    [last_readable] = search(client, "e4 e5")["games"]

    assert (before["next_move"]["san"], before["ended"]) == ("e5", False)
    assert (last_readable["next_move"], last_readable["ended"]) == (None, False)


def test_the_excluded_game_is_not_returned(client, store):
    store.add([game(1, "c4 e5", result="win"), game(2, "c4 c5", result="loss")])

    result = search(client, "c4", exclude=uuid_of(1))

    assert found(result) == [(uuid_of(2), 1)]
    assert result["record"] == {"wins": 0, "draws": 0, "losses": 1}


# After 2...d5 White may take on d6 in passing; the same pieces by the other order may not.
CAPTURE_IN_PASSING = "e4 Nf6 e5 d5"
WITHOUT_THE_CAPTURE = "e4 d5 e5 Nf6"


def test_a_legal_capture_in_passing_makes_another_position(client, store):
    store.add([game(1, CAPTURE_IN_PASSING), game(2, WITHOUT_THE_CAPTURE)])

    assert found(search(client, CAPTURE_IN_PASSING)) == [(uuid_of(1), 4)]
    assert found(search(client, WITHOUT_THE_CAPTURE)) == [(uuid_of(2), 4)]


@pytest.mark.parametrize("en_passant", ["-", "e3"])
def test_a_capture_in_passing_that_is_not_legal_does_not_count(en_passant, client, store):
    store.add([game(1, "e4 c5")])
    fen = f"rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq {en_passant} 0 1"

    response = client.get("/api/position-games", params={"fen": fen, "color": "white"})

    assert found(response.json()) == [(uuid_of(1), 1)]


def test_other_castling_rights_make_another_position(client, store):
    # The kings step out and back: the pieces stand as after 1.e4 e5, without castling.
    stepped_back = "e4 e5 Ke2 Ke7 Ke1 Ke8"
    store.add([game(1, "e4 e5"), game(2, stepped_back)])

    assert found(search(client, "e4 e5")) == [(uuid_of(1), 2), (uuid_of(2), 2)]
    assert found(search(client, stepped_back)) == [(uuid_of(2), 6)]


def test_the_other_side_to_move_makes_another_position(client, store):
    store.add([game(1, "e4 c5")])
    # The pieces of 1.e4, with White to move again.
    fen = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"

    response = client.get("/api/position-games", params={"fen": fen, "color": "white"})

    assert (response.json()["state"], response.json()["games"]) == ("searched", [])


def test_an_empty_collection_has_no_games(client):
    result = search(client, "c4")

    assert (result["state"], result["record"], result["games"]) == ("searched", NOTHING, [])


def test_games_that_arrive_after_a_search_are_found(client, substitute):
    first = archive_game(1, ended=NOW - timedelta(hours=2)) | {"pgn": "1. c4 e5 *"}
    second = archive_game(2, ended=NOW - timedelta(hours=1)) | {"pgn": "1. c4 c5 *"}
    month = {"year": NOW.year, "month": NOW.month}
    substitute.months[f"{NOW:%Y-%m}"] = [first]
    assert search(client, "c4")["games"] == []

    assert client.post("/api/games/months", json=month).status_code == 200
    assert found(search(client, "c4")) == [(uuid_of(1), 1)]

    substitute.months[f"{NOW:%Y-%m}"] = [first, second]
    assert client.post("/api/games/months", json=month).status_code == 200

    assert found(search(client, "c4")) == [(uuid_of(2), 1), (uuid_of(1), 1)]


def test_an_analysis_that_ends_after_a_search_gives_the_category(client, store):
    waiting = game(1, "c4 e5")
    store.add([waiting])
    assert search(client, "c4")["games"][0]["next_move"]["category"] is None
    analysed = game(1, "c4 e5", categories=["book", "blunder"])

    store.change(
        waiting, lambda stored: stored.model_copy(update={"analysis": analysed.analysis})
    )

    assert search(client, "c4")["games"][0]["next_move"]["category"] == "blunder"


def test_games_of_every_month_in_range_are_searched(client, store):
    choose(client, days=90)
    store.add([game(1, "c4 e5"), game(2, "c4 e5", ended=NOW - timedelta(days=75))])

    assert found(search(client, "c4")) == [(uuid_of(1), 1), (uuid_of(2), 1)]


def test_the_games_of_an_unreadable_month_are_left_out(client, store, tmp_path):
    choose(client, days=90)
    old = game(2, "c4 e5", ended=NOW - timedelta(days=75))
    store.add([game(1, "c4 e5"), old])
    month = datetime.fromtimestamp(old.end_time, UTC)
    (tmp_path / "data" / "games" / f"{month:%Y-%m}.json").write_text("half", encoding="utf-8")

    assert found(search(client, "c4")) == [(uuid_of(1), 1)]


def test_the_months_of_the_range_that_are_not_complete_are_named(client):
    choose(client, days=90)
    months = earlier_months_back(90)
    # It ended more than a day ago.
    past = months[1]
    assert search(client, "c4")["missing_months"] == months

    year, month = past.split("-")
    fetched = client.post("/api/games/months", json={"year": int(year), "month": int(month)})
    assert fetched.status_code == 200, fetched.text

    result = search(client, "c4")

    assert result["missing_months"] == [name for name in months if name != past]


def test_the_search_names_the_months_of_its_own_range(store, tmp_path):
    now = datetime(2026, 11, 15, 12, tzinfo=UTC)
    settings = SettingsStore(
        tmp_path / "data",
        engine=EngineSettings(lines=3, depth=20),
        position_search=PositionSearchSettings(days=40, max_move=15),
        history_reanalysis=HistoryReanalysisSettings(enabled=True),
    )
    asked = []

    def incomplete_months(since: datetime, until: datetime):
        asked.append((since, until))
        return (Month(2026, 10), Month(2026, 11))

    positions = PositionSearch(
        store, settings, now=lambda: now, incomplete_months=incomplete_months
    )

    result = positions.find(chess.Board(fen_after("c4")), "white")

    # November, the current month, is not named.
    assert result.missing_months == ("2026-10",)
    assert asked == [(now - timedelta(days=40), now)]


@pytest.mark.parametrize(
    ("now", "days", "fetched", "missing"),
    [
        pytest.param(
            datetime(2026, 11, 15, 12, tzinfo=UTC), 7, [], [], id="the current month alone"
        ),
        pytest.param(
            datetime(2026, 11, 15, 12, tzinfo=UTC),
            60,
            [Month(2026, 9), Month(2026, 10)],
            [],
            id="every earlier month complete",
        ),
        pytest.param(
            datetime(2026, 11, 15, 12, tzinfo=UTC),
            60,
            [Month(2026, 10)],
            ["2026-09"],
            id="an earlier month incomplete",
        ),
        pytest.param(
            datetime(2026, 12, 1, tzinfo=UTC),
            40,
            [Month(2026, 10), Month(2026, 11)],
            ["2026-11"],
            id="the first second of a month",
        ),
        pytest.param(
            datetime(2026, 12, 1, 23, 59, 59, tzinfo=UTC),
            40,
            [Month(2026, 10), Month(2026, 11)],
            ["2026-11"],
            id="the last second before the previous month can be complete",
        ),
        pytest.param(
            datetime(2026, 12, 2, tzinfo=UTC),
            40,
            [Month(2026, 10), Month(2026, 11)],
            [],
            id="a day after the end of the previous month",
        ),
        pytest.param(
            datetime(2027, 1, 1, tzinfo=UTC), 7, [], ["2026-12"], id="the first of a year"
        ),
        # Still November in UTC, which is how the months are divided.
        pytest.param(
            datetime(2026, 12, 1, 1, tzinfo=timezone(timedelta(hours=2))),
            40,
            [Month(2026, 10)],
            [],
            id="a clock ahead of UTC",
        ),
    ],
)
def test_the_current_month_is_not_named_among_the_missing_ones(
    now, days, fetched, missing, config_data, substitute, store, tmp_path
):
    chess_com = ChessComConfig(**config_data["chess_com"])
    synchronization = Synchronization(
        chess_com,
        ChessCom(chess_com, transport=httpx.MockTransport(substitute)),
        store,
        GameFeed(),
        range_days=lambda: days,
        now=lambda: now,
    )
    for month in fetched:
        synchronization.fetch_month(month)
    settings = SettingsStore(
        tmp_path / "data",
        engine=EngineSettings(lines=3, depth=20),
        position_search=PositionSearchSettings(days=days, max_move=15),
        history_reanalysis=HistoryReanalysisSettings(enabled=True),
    )
    positions = PositionSearch(
        store,
        settings,
        now=lambda: now,
        incomplete_months=synchronization.incomplete_months,
    )
    app = FastAPI()
    app.include_router(position_games_router(positions))

    result = positions.find(chess.Board(fen_after("c4")), "white")
    answered = search(TestClient(app), "c4")

    assert result.missing_months == tuple(missing)
    assert answered["missing_months"] == missing


def test_an_unreadable_settings_file_is_reported(client, tmp_path):
    path = tmp_path / "data" / "settings.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("not JSON", encoding="utf-8")

    response = client.get(
        "/api/position-games", params={"fen": fen_after("c4"), "color": "white"}
    )

    assert response.status_code == 500
    assert "settings.json" in response.json()["detail"]


@pytest.mark.parametrize(
    "params",
    [
        {"color": "white"},
        {"fen": fen_after("c4")},
        {"fen": "", "color": "white"},
        {"fen": "not a position", "color": "white"},
        # No kings.
        {"fen": "8/8/8/8/8/8/8/8 w - - 0 1", "color": "white"},
        {"fen": fen_after("c4"), "color": "green"},
    ],
)
def test_a_wrong_position_or_colour_is_refused(params, client):
    assert client.get("/api/position-games", params=params).status_code == 422

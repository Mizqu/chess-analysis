"""The synchronisation with chess.com (specification 4.8 and chapter 5)."""

import json
import logging
import threading
import time
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from chess_com_substitute import ChessComSubstitute, archive_game
from served_app import wait_for

from chess_analysis.chess_com import ChessCom, ChessComError, ChessComRateLimited, Month
from chess_analysis.config import ChessComConfig
from chess_analysis.game_collection.events import GameFeed
from chess_analysis.game_collection.storage import GameStore
from chess_analysis.game_collection.synchronization import Synchronization
from chess_analysis.repertoire.storage import DataFileError

NOVEMBER = Month(2026, 11)
OCTOBER_GAME = datetime(2026, 10, 20, tzinfo=UTC)
START = datetime(2026, 11, 15, 12, 0, tzinfo=UTC)
IDLE_AFTER = 30 * 60


class Time:
    """The date and the clock of the intervals, which pass only when a test says so."""

    def __init__(self, start: datetime) -> None:
        self.moment = start
        self.seconds = 1000.0

    def now(self) -> datetime:
        return self.moment

    def clock(self) -> float:
        return self.seconds

    def pass_(self, seconds: float) -> None:
        self.seconds += seconds
        self.moment += timedelta(seconds=seconds)


class Collection:
    """A synchronisation on the data directory of the test, as one run of the application."""

    def __init__(self, config_data, answer, passing: Time, data_dir) -> None:
        settings = ChessComConfig(**config_data["chess_com"])
        self.store = GameStore(data_dir)
        feed = GameFeed()
        self.events = feed.subscribe()
        client = ChessCom(settings, transport=httpx.MockTransport(answer), clock=passing.clock)
        self.sync = Synchronization(
            settings, client, self.store, feed, clock=passing.clock, now=passing.now
        )

    def uuids(self) -> list[str]:
        return [game.uuid for game in self.store.games()]


def uuids(*numbers: int) -> list[str]:
    return [archive_game(number)["uuid"] for number in numbers]


def game_at(number: int, day: int = 10) -> dict:
    """A game of November; a later `number` is a later game."""
    return archive_game(number, ended=datetime(2026, 11, day, 10, number, tzinfo=UTC))


@pytest.fixture
def substitute() -> ChessComSubstitute:
    return ChessComSubstitute()


@pytest.fixture
def passing() -> Time:
    return Time(START)


@pytest.fixture
def run(config_data, substitute, passing, tmp_path):
    return lambda: Collection(config_data, substitute, passing, tmp_path)


@pytest.fixture
def collection(run) -> Collection:
    return run()


def test_the_first_check_of_an_empty_collection_imports_the_current_month(
    collection, substitute, passing
):
    substitute.months["2026-11"] = [game_at(1), game_at(2)]
    substitute.months["2026-10"] = [archive_game(3, ended=OCTOBER_GAME)]

    collection.sync.check()

    assert substitute.asked_months() == ["2026-11"]
    assert collection.uuids() == uuids(2, 1)
    status = collection.sync.status()
    assert (status.checked_at, status.outcome, status.added, status.message) == (
        START,
        "new_games",
        2,
        None,
    )
    assert status.next_check_at == START + timedelta(seconds=20)


def test_a_check_announces_each_new_game_and_then_its_status(collection, substitute):
    substitute.months["2026-11"] = [game_at(1), game_at(2)]

    collection.sync.check()
    events = collection.events.take()

    assert [name for name, _ in events] == ["game_added", "game_added", "sync_status"]
    assert [data["uuid"] for _, data in events[:2]] == uuids(1, 2)
    assert "pgn" not in events[0][1]
    assert events[2][1]["outcome"] == "new_games"

    collection.sync.check()

    assert [name for name, _ in collection.events.take()] == ["sync_status"]


def test_an_unchanged_month_is_answered_by_its_etag(collection, substitute, passing):
    substitute.months["2026-11"] = [game_at(1)]
    collection.sync.check()
    passing.pass_(20)

    collection.sync.check()

    first, second = substitute.requests[-2:]
    assert "If-None-Match" not in first.headers
    assert second.headers["If-None-Match"].startswith('W/"')
    status = collection.sync.status()
    assert (status.checked_at, status.outcome, status.added) == (passing.moment, "unchanged", 0)
    assert collection.uuids() == uuids(1)


def test_the_user_is_asked_about_once_in_a_run(collection, substitute):
    collection.sync.check()
    collection.sync.check()

    archives = [r for r in substitute.requests if r.url.path.endswith("/archives")]
    assert len(archives) == 1
    assert substitute.requests[0] is archives[0]


def test_the_etag_and_the_latest_result_survive_a_restart(run, substitute):
    substitute.months["2026-11"] = [game_at(1)]
    run().sync.check()

    restarted = run()

    assert restarted.sync.status().outcome == "new_games"
    assert restarted.sync.seconds_until_due() == 0
    restarted.sync.check()
    assert "If-None-Match" in substitute.requests[-1].headers
    assert restarted.sync.status().outcome == "unchanged"


def test_the_state_file_records_each_month(collection, substitute, tmp_path):
    collection.sync.check()

    state = json.loads((tmp_path / "games" / "sync.json").read_text(encoding="utf-8"))

    assert state["schema_version"] == 1
    assert state["months"]["2026-11"]["etag"].startswith('W/"')
    assert datetime.fromisoformat(state["months"]["2026-11"]["checked_at"]) == START
    assert state["last"]["outcome"] == "unchanged"


def test_only_new_games_of_a_changed_month_are_added(collection, substitute):
    substitute.months["2026-11"] = [game_at(1)]
    collection.sync.check()
    substitute.months["2026-11"] = [game_at(1), game_at(2), game_at(2)]

    collection.sync.check()

    assert collection.uuids() == uuids(2, 1)
    assert collection.sync.status().added == 1


def test_the_interval_grows_without_new_games_and_returns_with_one(
    collection, substitute, passing
):
    substitute.months["2026-11"] = [game_at(1)]
    collection.sync.check()
    assert collection.sync.seconds_until_due() == 20

    passing.pass_(IDLE_AFTER)
    collection.sync.check()
    assert collection.sync.seconds_until_due() == 300

    passing.pass_(300)
    substitute.months["2026-11"].append(game_at(2))
    collection.sync.check()
    assert collection.sync.seconds_until_due() == 20


def test_asking_for_a_check_returns_to_the_short_interval(collection, passing):
    passing.pass_(IDLE_AFTER)
    collection.sync.check()

    collection.sync.request_check()

    assert collection.sync.seconds_until_due() == 0
    collection.sync.check()
    assert collection.sync.seconds_until_due() == 20


@pytest.mark.parametrize(
    ("moment", "months"),
    [
        (datetime(2026, 11, 30, 23, 59, 59, tzinfo=UTC), ["2026-11"]),
        (datetime(2026, 12, 1, 0, 0, 0, tzinfo=UTC), ["2026-12", "2026-11"]),
        (datetime(2026, 12, 1, 23, 59, 59, tzinfo=UTC), ["2026-12", "2026-11"]),
        (datetime(2026, 12, 2, 0, 0, 0, tzinfo=UTC), ["2026-12"]),
        (datetime(2027, 1, 1, 8, 0, 0, tzinfo=UTC), ["2027-01", "2026-12"]),
    ],
)
def test_the_previous_month_is_checked_during_the_first_day(
    moment, months, collection, substitute, passing
):
    passing.moment = moment

    collection.sync.check()

    assert substitute.asked_months() == months


def test_a_game_that_ended_just_before_the_new_month_still_arrives(
    collection, substitute, passing
):
    passing.moment = datetime(2026, 11, 30, 23, 59, 50, tzinfo=UTC)
    substitute.months["2026-11"] = [game_at(1)]
    collection.sync.check()
    late = archive_game(2, ended=datetime(2026, 11, 30, 23, 59, 55, tzinfo=UTC))
    substitute.months["2026-11"].append(late)
    passing.pass_(20)

    collection.sync.check()

    assert collection.uuids() == uuids(2, 1)
    assert collection.sync.status().outcome == "new_games"
    # Each month is asked for with its own ETag.
    december, november = substitute.requests[-2:]
    assert "If-None-Match" not in december.headers
    assert "If-None-Match" in november.headers


def test_a_current_month_answered_with_404_is_no_error(collection, substitute):
    collection.sync.check()
    substitute.replies.append(httpx.Response(404))

    collection.sync.check()

    status = collection.sync.status()
    assert (status.outcome, status.message) == ("unchanged", None)


def test_after_a_429_the_checks_pause_for_a_minute(collection, substitute, passing):
    collection.sync.check()
    substitute.replies.append(httpx.Response(429))
    collection.sync.check()

    status = collection.sync.status()
    assert status.outcome == "error"
    assert "429" in status.message
    assert status.next_check_at == passing.moment + timedelta(seconds=60)
    collection.sync.request_check()
    assert collection.sync.seconds_until_due() == 60
    sent = len(substitute.requests)
    with pytest.raises(ChessComRateLimited):
        collection.sync.fetch_month(Month(2026, 10))
    assert len(substitute.requests) == sent

    passing.pass_(60)
    collection.sync.check()

    assert collection.sync.status().outcome == "unchanged"
    assert collection.sync.seconds_until_due() == 20


@pytest.mark.parametrize(
    "reply", [httpx.ConnectError("no network"), httpx.Response(500), httpx.Response(502)]
)
def test_an_unavailable_chess_com_is_an_error_until_the_next_check(
    reply, collection, substitute, passing
):
    substitute.months["2026-11"] = [game_at(1)]
    collection.sync.check()
    substitute.replies.append(reply)
    passing.pass_(20)

    collection.sync.check()

    status = collection.sync.status()
    assert status.outcome == "error"
    assert "chess.com" in status.message
    assert status.next_check_at == passing.moment + timedelta(seconds=20)
    assert collection.uuids() == uuids(1)

    substitute.months["2026-11"].append(game_at(2))
    collection.sync.check()

    assert collection.uuids() == uuids(2, 1)
    assert collection.sync.status().message is None
    # The ETag of the games that were stored is still the one that is sent.
    assert "If-None-Match" in substitute.requests[-1].headers


def test_an_unknown_user_is_reported_by_name_and_asked_about_again(
    collection, substitute, caplog
):
    substitute.known_user = False

    with caplog.at_level(logging.DEBUG, logger="chess_analysis"):
        collection.sync.check()

    status = collection.sync.status()
    assert status.outcome == "error"
    assert "Test-Player" in status.message
    assert substitute.asked_months() == []
    assert caplog.records
    assert "test-player" not in caplog.text.lower()

    substitute.known_user = True
    collection.sync.check()

    assert collection.sync.status().outcome == "unchanged"
    assert substitute.asked_months() == ["2026-11"]


def test_a_game_of_an_unexpected_shape_is_reported_while_the_rest_is_stored(
    collection, substitute
):
    broken = game_at(2)
    del broken["white"]
    substitute.months["2026-11"] = [game_at(1), broken]

    collection.sync.check()

    status = collection.sync.status()
    assert (status.outcome, status.added) == ("error", 1)
    assert "2026-11: 1" in status.message
    assert collection.uuids() == uuids(1)

    # Nothing has changed, so the game is still left out.
    collection.sync.check()
    assert "If-None-Match" in substitute.requests[-1].headers
    assert collection.sync.status().message == status.message

    substitute.months["2026-11"] = [game_at(1), game_at(2)]
    collection.sync.check()
    assert collection.sync.status().outcome == "new_games"
    assert collection.sync.status().message is None


def test_a_month_of_an_unexpected_shape_is_asked_for_in_full_again(collection, substitute):
    substitute.months["2026-11"] = [game_at(1)]
    collection.sync.check()
    substitute.replies.append(httpx.Response(200, json={"games": None}, headers={"ETag": "bad"}))

    collection.sync.check()

    assert collection.sync.status().outcome == "error"
    assert "2026-11" in collection.sync.status().message
    collection.sync.check()
    assert substitute.requests[-1].headers["If-None-Match"] != "bad"
    assert collection.sync.status().outcome == "unchanged"


def test_variants_do_not_reach_the_collection(collection, substitute):
    substitute.months["2026-11"] = [game_at(1), archive_game(2, rules="chess960")]

    collection.sync.check()

    assert collection.uuids() == uuids(1)
    assert collection.sync.status().outcome == "new_games"


def test_a_month_file_that_cannot_be_read_is_reported_and_asked_for_again(
    collection, substitute, tmp_path
):
    broken = tmp_path / "games" / "2026-11.json"
    broken.parent.mkdir()
    broken.write_text("half a fi", encoding="utf-8")
    substitute.months["2026-11"] = [game_at(1)]

    collection.sync.check()
    collection.sync.check()

    assert collection.sync.status().outcome == "error"
    assert "2026-11.json" in collection.sync.status().message
    assert broken.read_text(encoding="utf-8") == "half a fi"
    assert "If-None-Match" not in substitute.requests[-1].headers
    with pytest.raises(DataFileError):
        collection.sync.fetch_month(NOVEMBER)


def test_an_earlier_month_is_fetched_on_request_without_repeats(collection, substitute):
    substitute.months["2026-10"] = [archive_game(1, ended=OCTOBER_GAME)]

    first = collection.sync.fetch_month(Month(2026, 10))
    substitute.months["2026-10"].append(archive_game(2, ended=OCTOBER_GAME))
    second = collection.sync.fetch_month(Month(2026, 10))

    assert (first.month, first.added, first.problem) == ("2026-10", 1, None)
    assert second.added == 1
    assert sorted(collection.uuids()) == uuids(1, 2)
    assert collection.sync.status().outcome == "new_games"


def test_fetching_a_month_asks_for_all_of_it(collection, substitute, tmp_path):
    substitute.months["2026-11"] = [game_at(1)]
    collection.sync.check()
    # Removed by the user: the next fetch brings the games back.
    (tmp_path / "games" / "2026-11.json").unlink()

    imported = collection.sync.fetch_month(NOVEMBER)

    assert "If-None-Match" not in substitute.requests[-1].headers
    assert imported.added == 1
    assert collection.uuids() == uuids(1)


@pytest.mark.parametrize(
    ("month", "ended", "interval"),
    [(NOVEMBER, START, 20), (Month(2026, 10), OCTOBER_GAME, 300)],
    ids=["current month", "earlier month"],
)
def test_only_a_game_of_the_current_month_fetched_by_hand_shortens_the_interval(
    month, ended, interval, collection, substitute, passing
):
    passing.pass_(IDLE_AFTER)
    collection.sync.check()
    substitute.months[str(month)] = [archive_game(1, ended=ended)]

    collection.sync.fetch_month(month)
    collection.sync.check()

    assert collection.sync.seconds_until_due() == interval


def test_a_failed_fetch_raises_and_shows_in_the_status(collection, substitute):
    substitute.known_user = False

    with pytest.raises(ChessComError):
        collection.sync.fetch_month(Month(2026, 10))

    assert collection.sync.status().outcome == "error"
    assert collection.events.take()[-1][0] == "sync_status"


def test_checks_and_fetches_ask_one_at_a_time_and_lose_no_game(
    config_data, substitute, passing, tmp_path
):
    substitute.months["2026-11"] = [game_at(number) for number in range(1, 21)]
    one_request = threading.Lock()
    overlapped = []

    def slow(request: httpx.Request) -> httpx.Response:
        alone = one_request.acquire(blocking=False)
        overlapped.append(not alone)
        time.sleep(0.01)
        try:
            return substitute(request)
        finally:
            if alone:
                one_request.release()

    collection = Collection(config_data, slow, passing, tmp_path)
    check = collection.sync.check
    fetch = lambda: collection.sync.fetch_month(NOVEMBER)
    threads = [threading.Thread(target=run) for run in (check, fetch) * 3]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)

    # The question about the user and one for the month of each check and fetch.
    assert len(overlapped) == 7
    assert not any(overlapped)
    assert collection.uuids() == uuids(*range(20, 0, -1))


def test_a_running_synchronisation_checks_on_request_and_stops_at_once(
    collection, substitute
):
    substitute.months["2026-11"] = [game_at(1)]
    others = set(threading.enumerate())

    collection.sync.start()
    wait_for(lambda: collection.sync.status().outcome == "new_games")
    substitute.months["2026-11"].append(game_at(2))
    collection.sync.request_check()
    wait_for(lambda: len(collection.uuids()) == 2)
    asked = time.monotonic()
    collection.sync.close()

    # The next check is 20 s away, and the stop does not wait for it.
    assert time.monotonic() - asked < 2
    assert set(threading.enumerate()) <= others


def test_a_check_that_fails_unexpectedly_is_logged_without_its_message(
    collection, substitute, caplog
):
    substitute.replies.append(RuntimeError("opponent-1 says hello"))

    collection.sync.start()
    wait_for(lambda: "RuntimeError" in caplog.text)
    collection.sync.close()

    assert "opponent-1" not in caplog.text
    # The next check waits for its interval, so a lasting failure does not spin.
    assert len(substitute.requests) == 1


@pytest.mark.parametrize("by_hand", [False, True])
def test_new_games_are_stored_prepared_and_announced_after_their_news(
    config_data, substitute, passing, tmp_path, by_hand
):
    store = GameStore(tmp_path)
    feed = GameFeed()
    events = feed.subscribe()
    announced = []
    sync = Synchronization(
        ChessComConfig(**config_data["chess_com"]),
        ChessCom(
            ChessComConfig(**config_data["chess_com"]),
            transport=httpx.MockTransport(substitute),
            clock=passing.clock,
        ),
        store,
        feed,
        clock=passing.clock,
        now=passing.now,
        prepare=lambda game: game.model_copy(update={"opening_id": "english"}),
        on_new_games=lambda: announced.append([name for name, _ in events.take()]),
    )
    substitute.months["2026-11"] = [game_at(1)]

    for _ in range(2):
        if by_hand:
            sync.fetch_month(NOVEMBER)
        else:
            sync.check()

    assert [game.opening_id for game in store.games()] == ["english"]
    # Once, for the first import, after the news of it.
    assert announced == [["game_added", "sync_status"]]

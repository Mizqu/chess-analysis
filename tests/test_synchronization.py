"""The synchronisation with chess.com (specification 4.8 and chapter 5), and the months
of the range of the position search (position games specification 4.4).
"""

import hashlib
import json
import logging
import threading
import time
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from chess_com_substitute import USERNAME, ChessComSubstitute, archive_game
from served_app import wait_for

from chess_analysis.chess_com import ChessCom, ChessComError, ChessComRateLimited, Month
from chess_analysis.config import ChessComConfig
from chess_analysis.game_collection.analyses import GameAnalysis
from chess_analysis.game_collection.events import GameFeed
from chess_analysis.game_collection.games import select_games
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
    """A synchronisation on the data directory of the test, as one run of the application.

    `days` is the range of the position search. One day stays within the current month,
    apart from the first day of a month, so a test of the months of a range sets more.
    """

    def __init__(self, config_data, answer, passing: Time, data_dir) -> None:
        self.days = 1
        settings = ChessComConfig(**config_data["chess_com"])
        self.store = GameStore(data_dir)
        feed = GameFeed()
        self.events = feed.subscribe()
        client = ChessCom(settings, transport=httpx.MockTransport(answer), clock=passing.clock)
        self.sync = Synchronization(
            settings,
            client,
            self.store,
            feed,
            range_days=lambda: self.days,
            clock=passing.clock,
            now=passing.now,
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

    assert state["schema_version"] == 2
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
        range_days=lambda: 1,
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


# The months of the range of the position search (position games specification 4.4).

# From START, 90 days reach back to 17 August.
RANGE = ["2026-11", "2026-10", "2026-09", "2026-08"]


def in_month(number: int, month: int) -> dict:
    return archive_game(number, ended=datetime(2026, month, 20, number, tzinfo=UTC))


def asked_by_a_check(collection, substitute) -> list[str]:
    """The months that a check asks for, in order."""
    before = len(substitute.asked_months())
    collection.sync.check()
    return substitute.asked_months()[before:]


def test_the_first_check_of_an_empty_collection_imports_every_month_of_the_range(
    collection, substitute
):
    collection.days = 90
    substitute.months = {
        "2026-11": [game_at(1)],
        "2026-10": [in_month(2, 10)],
        "2026-08": [in_month(3, 8)],
        # Ends before the range starts.
        "2026-07": [in_month(4, 7)],
    }

    asked = asked_by_a_check(collection, substitute)

    # The current month first, so that no older one holds it up.
    assert asked == RANGE
    assert collection.uuids() == uuids(1, 2, 3)
    status = collection.sync.status()
    assert (status.outcome, status.added, status.message) == ("new_games", 3, None)


@pytest.mark.parametrize(
    ("moment", "days", "months"),
    [
        # The range starts with the first second of November.
        (datetime(2026, 11, 15, tzinfo=UTC), 14, ["2026-11"]),
        # A second earlier is in October.
        (datetime(2026, 11, 14, 23, 59, 59, tzinfo=UTC), 14, ["2026-11", "2026-10"]),
        (datetime(2027, 1, 20, tzinfo=UTC), 30, ["2027-01", "2026-12"]),
        # A whole February lies between the two ends.
        (datetime(2027, 3, 2, tzinfo=UTC), 31, ["2027-03", "2027-02", "2027-01"]),
        # The first day of a month, whose previous month is asked for once.
        (datetime(2026, 12, 1, 12, tzinfo=UTC), 40, ["2026-12", "2026-11", "2026-10"]),
    ],
)
def test_the_months_of_the_range_are_those_that_it_overlaps(
    moment, days, months, collection, substitute, passing
):
    passing.moment = moment
    collection.days = days

    assert asked_by_a_check(collection, substitute) == months


def test_a_complete_month_is_not_asked_for_again(run, substitute, passing):
    collection = run()
    collection.days = 90
    collection.sync.check()

    for _ in range(3):
        passing.pass_(20)
        assert asked_by_a_check(collection, substitute) == ["2026-11"]

    restarted = run()
    restarted.days = 90
    assert asked_by_a_check(restarted, substitute) == ["2026-11"]


@pytest.mark.parametrize("reply", ["games", "404"])
@pytest.mark.parametrize(
    ("moment", "complete"),
    [
        (datetime(2026, 12, 1, 23, 59, 59, tzinfo=UTC), False),
        (datetime(2026, 12, 2, 0, 0, 0, tzinfo=UTC), True),
    ],
)
def test_a_month_is_complete_when_fetched_a_day_after_its_end(
    moment, complete, reply, collection, substitute, passing
):
    passing.moment = moment
    collection.days = 5
    if reply == "404":
        substitute.month_replies["2026-11"] = httpx.Response(404)
    assert asked_by_a_check(collection, substitute) == ["2026-12", "2026-11"]
    assert collection.sync.status().message is None

    # Past the first day, so only a month that is not complete is asked for beside December.
    passing.moment = datetime(2026, 12, 2, 6, tzinfo=UTC)
    passing.seconds += 20

    again = ["2026-12"] if complete else ["2026-12", "2026-11"]
    assert asked_by_a_check(collection, substitute) == again
    # Now it is complete either way.
    assert asked_by_a_check(collection, substitute) == ["2026-12"]


def test_a_month_fetched_before_its_end_is_asked_for_again_with_its_etag(
    run, substitute, passing
):
    substitute.months["2026-11"] = [game_at(1)]
    run().sync.check()
    assert "If-None-Match" not in substitute.requests[-1].headers
    passing.moment = datetime(2026, 12, 10, tzinfo=UTC)
    restarted = run()
    restarted.days = 30

    assert asked_by_a_check(restarted, substitute) == ["2026-12", "2026-11"]

    assert substitute.requests[-1].headers["If-None-Match"].startswith('W/"')
    # Unchanged since, and complete by that answer.
    assert restarted.sync.status().outcome == "unchanged"
    assert asked_by_a_check(restarted, substitute) == ["2026-12"]


def test_the_month_that_just_ended_is_completed_by_a_running_application(
    collection, substitute, passing
):
    passing.moment = datetime(2026, 11, 30, 23, 59, 50, tzinfo=UTC)
    collection.days = 30
    collection.sync.check()
    # Into the second day of December.
    passing.pass_(24 * 3600 + 20)

    assert asked_by_a_check(collection, substitute) == ["2026-12", "2026-11"]
    assert asked_by_a_check(collection, substitute) == ["2026-12"]


@pytest.mark.parametrize(
    "reply",
    [
        httpx.ConnectError("no network"),
        httpx.Response(500),
        httpx.Response(200, json={"games": None}),
    ],
    ids=["offline", "status 500", "unexpected shape"],
)
def test_a_month_that_is_not_given_is_asked_for_again_with_the_next_check(
    reply, collection, substitute, passing
):
    collection.days = 90
    substitute.months = {"2026-11": [game_at(1)], "2026-09": [in_month(3, 9)]}
    substitute.month_replies["2026-10"] = reply

    assert asked_by_a_check(collection, substitute) == RANGE

    # Neither the current month nor a further one waits for it.
    assert collection.uuids() == uuids(1, 3)
    status = collection.sync.status()
    assert (status.outcome, status.added) == ("error", 2)
    assert "chess.com" in status.message
    assert status.next_check_at == passing.moment + timedelta(seconds=20)

    passing.pass_(20)
    assert asked_by_a_check(collection, substitute) == ["2026-11", "2026-10"]
    assert collection.sync.status().outcome == "error"

    del substitute.month_replies["2026-10"]
    substitute.months["2026-10"] = [in_month(2, 10)]
    passing.pass_(20)
    assert asked_by_a_check(collection, substitute) == ["2026-11", "2026-10"]

    assert collection.uuids() == uuids(1, 2, 3)
    assert collection.sync.status().message is None
    assert asked_by_a_check(collection, substitute) == ["2026-11"]


def test_a_month_that_cannot_be_stored_is_not_complete(collection, substitute, tmp_path):
    broken = tmp_path / "games" / "2026-10.json"
    broken.parent.mkdir()
    broken.write_text("half a fi", encoding="utf-8")
    collection.days = 30
    substitute.months["2026-10"] = [in_month(1, 10)]
    collection.sync.check()
    assert "2026-10.json" in collection.sync.status().message

    broken.unlink()

    assert asked_by_a_check(collection, substitute) == ["2026-11", "2026-10"]
    assert collection.uuids() == uuids(1)
    assert asked_by_a_check(collection, substitute) == ["2026-11"]


def test_a_month_with_a_game_that_cannot_be_read_counts_as_fetched(collection, substitute):
    broken = in_month(2, 10)
    del broken["white"]
    collection.days = 30
    substitute.months["2026-10"] = [in_month(1, 10), broken]
    collection.sync.check()
    assert "2026-10: 1" in collection.sync.status().message

    assert asked_by_a_check(collection, substitute) == ["2026-11"]


def test_a_429_ends_the_check_and_the_months_follow_after_the_pause(
    collection, substitute, passing
):
    collection.days = 90
    substitute.month_replies["2026-10"] = httpx.Response(429)

    assert asked_by_a_check(collection, substitute) == ["2026-11", "2026-10"]

    status = collection.sync.status()
    assert status.outcome == "error"
    # One reason, however many months wait.
    assert status.message.count("429") == 1
    assert status.next_check_at == passing.moment + timedelta(seconds=60)
    collection.sync.request_range_check()
    assert collection.sync.seconds_until_due() == 60

    del substitute.month_replies["2026-10"]
    passing.pass_(60)
    assert asked_by_a_check(collection, substitute) == RANGE
    assert collection.sync.status().outcome == "unchanged"


def test_an_unknown_user_is_asked_about_once_in_a_check_of_several_months(
    collection, substitute
):
    substitute.known_user = False
    collection.days = 90

    collection.sync.check()

    assert len(substitute.requests) == 1


def test_older_months_do_not_shorten_the_interval(collection, substitute, passing):
    collection.days = 30
    substitute.months["2026-10"] = [in_month(1, 10)]
    passing.pass_(IDLE_AFTER)

    collection.sync.check()

    assert collection.sync.status().outcome == "new_games"
    assert collection.sync.seconds_until_due() == 300


def test_a_game_of_the_previous_month_still_shortens_the_interval_on_the_first_day(
    collection, substitute, passing
):
    passing.moment = datetime(2026, 12, 1, 8, tzinfo=UTC)
    substitute.months["2026-11"] = [game_at(1, day=30)]
    passing.pass_(IDLE_AFTER)

    collection.sync.check()

    assert collection.sync.seconds_until_due() == 20


def test_a_changed_range_is_checked_at_once_without_shortening_the_interval(
    collection, substitute, passing
):
    passing.pass_(IDLE_AFTER)
    collection.sync.check()
    assert collection.sync.seconds_until_due() == 300
    substitute.months["2026-09"] = [in_month(1, 9)]
    collection.days = 90

    collection.sync.request_range_check()

    assert collection.sync.seconds_until_due() == 0
    assert asked_by_a_check(collection, substitute) == RANGE
    assert collection.uuids() == uuids(1)
    assert collection.sync.seconds_until_due() == 300


def test_a_narrower_range_removes_nothing(collection, substitute):
    collection.days = 90
    substitute.months["2026-08"] = [in_month(1, 8)]
    collection.sync.check()
    collection.days = 1

    assert asked_by_a_check(collection, substitute) == ["2026-11"]

    assert collection.uuids() == uuids(1)


def test_a_month_fetched_by_hand_is_complete(collection, substitute):
    collection.sync.fetch_month(Month(2026, 10))
    collection.days = 30

    assert asked_by_a_check(collection, substitute) == ["2026-11"]


def test_a_month_fetched_by_hand_too_early_is_not_complete(collection, substitute, passing):
    passing.moment = datetime(2026, 11, 1, 23, 0, tzinfo=UTC)
    collection.sync.fetch_month(Month(2026, 10))
    passing.moment = datetime(2026, 11, 15, tzinfo=UTC)
    collection.days = 30

    assert asked_by_a_check(collection, substitute) == ["2026-11", "2026-10"]


def test_a_month_that_could_not_be_fetched_by_hand_is_not_complete(collection, substitute):
    substitute.month_replies["2026-10"] = httpx.Response(500)
    with pytest.raises(ChessComError):
        collection.sync.fetch_month(Month(2026, 10))
    del substitute.month_replies["2026-10"]
    collection.days = 30

    assert asked_by_a_check(collection, substitute) == ["2026-11", "2026-10"]


def test_a_complete_month_stays_complete_when_fetching_it_again_fails(collection, substitute):
    collection.sync.fetch_month(Month(2026, 10))
    substitute.month_replies["2026-10"] = httpx.Response(500)
    with pytest.raises(ChessComError):
        collection.sync.fetch_month(Month(2026, 10))
    collection.days = 30

    assert asked_by_a_check(collection, substitute) == ["2026-11"]


def test_the_state_file_says_which_months_are_complete(collection, tmp_path):
    collection.days = 30

    collection.sync.check()

    months = json.loads((tmp_path / "games" / "sync.json").read_text(encoding="utf-8"))["months"]
    assert {month: record["completed"] for month, record in months.items()} == {
        "2026-11": False,
        "2026-10": True,
    }


def test_no_month_of_a_state_file_of_the_first_version_is_complete(run, substitute, tmp_path):
    path = tmp_path / "games" / "sync.json"
    path.parent.mkdir()
    # Fetched well after its end, which the first version did not record.
    record = {"etag": 'W/"old"', "checked_at": "2026-11-10T08:00:00Z", "problem": None}
    first = {"schema_version": 1, "months": {"2026-10": record}, "last": None}
    path.write_text(json.dumps(first), encoding="utf-8")
    collection = run()
    collection.days = 30

    assert asked_by_a_check(collection, substitute) == ["2026-11", "2026-10"]

    assert substitute.requests[-1].headers["If-None-Match"] == 'W/"old"'
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored["schema_version"] == 2
    assert stored["months"]["2026-10"]["completed"] is True


def test_the_incomplete_months_of_a_range_are_named_oldest_first(collection, substitute):
    since = START - timedelta(days=90)

    def incomplete() -> list[str]:
        return [str(month) for month in collection.sync.incomplete_months(since, START)]

    assert incomplete() == ["2026-08", "2026-09", "2026-10", "2026-11"]
    collection.days = 90
    substitute.month_replies["2026-09"] = httpx.Response(500)

    collection.sync.check()

    # The current month is never complete: it has not ended.
    assert incomplete() == ["2026-09", "2026-11"]


def test_a_range_that_cannot_be_read_leaves_the_current_month_checked(
    config_data, substitute, passing, tmp_path, caplog
):
    settings = ChessComConfig(**config_data["chess_com"])

    def unreadable() -> int:
        raise DataFileError("Nie można odczytać pliku danych settings.json")

    sync = Synchronization(
        settings,
        ChessCom(settings, transport=httpx.MockTransport(substitute), clock=passing.clock),
        GameStore(tmp_path),
        GameFeed(),
        range_days=unreadable,
        clock=passing.clock,
        now=passing.now,
    )

    sync.check()

    assert substitute.asked_months() == ["2026-11"]
    assert sync.status().outcome == "unchanged"
    assert "settings.json" in caplog.text


# A game that the archive reports again with other data (finished game import specification 4.4).


def stored_with_analysis(collection):
    """Game 1 of November, stored with a ready analysis, as an earlier check left it."""
    analysis = GameAnalysis(state="ready", depth=16)
    [game] = collection.store.games()
    collection.store.change(game, lambda stored: stored.model_copy(update={"analysis": analysis}))
    collection.events.take()


def test_a_game_that_the_archive_changes_is_replaced_and_not_counted_as_new(
    collection, substitute
):
    substitute.months["2026-11"] = [game_at(1)]
    collection.sync.check()
    stored_with_analysis(collection)
    changed = game_at(1)
    changed["white"]["rating"] = 1234
    substitute.months["2026-11"] = [changed]

    collection.sync.check()

    [game] = collection.store.games()
    assert (game.white.rating, game.analysis.state) == (1234, "ready")
    status = collection.sync.status()
    assert (status.outcome, status.added) == ("unchanged", 0)
    events = collection.events.take()
    assert [name for name, _ in events] == ["analysis_progress", "sync_status"]
    assert events[0][1] == {
        "uuid": game.uuid,
        "analysis_state": "ready",
        "error_counts": {"miss": 0, "mistake": 0, "blunder": 0},
        # An analysis without moves: neither side made one.
        "accuracy": {"white": None, "black": None},
        "chess_com_accuracy": None,
        "analysed_positions": None,
        "total_positions": None,
    }


def test_a_game_of_other_moves_is_announced_as_queued_and_wakes_the_queue(
    config_data, substitute, passing, tmp_path
):
    store = GameStore(tmp_path)
    feed = GameFeed()
    events = feed.subscribe()
    woken = []
    settings = ChessComConfig(**config_data["chess_com"])
    sync = Synchronization(
        settings,
        ChessCom(settings, transport=httpx.MockTransport(substitute), clock=passing.clock),
        store,
        feed,
        range_days=lambda: 1,
        clock=passing.clock,
        now=passing.now,
        on_new_games=lambda: woken.append(True),
    )
    substitute.months["2026-11"] = [game_at(1)]
    sync.check()
    [game] = store.games()
    ready = GameAnalysis(state="ready")
    store.change(game, lambda stored: stored.model_copy(update={"analysis": ready}))
    events.take()
    woken.clear()
    other_moves = game_at(1)
    other_moves["pgn"] = "1. d4 d5 *"
    substitute.months["2026-11"] = [other_moves]

    sync.check()

    assert store.games()[0].analysis is None
    [(name, data), _] = events.take()
    assert (name, data["analysis_state"]) == ("analysis_progress", "queued")
    assert woken == [True]


def test_an_unchanged_archive_writes_no_file_and_announces_nothing(
    collection, substitute, tmp_path
):
    substitute.months["2026-11"] = [game_at(1)]
    collection.sync.check()
    collection.events.take()
    path = tmp_path / "games" / "2026-11.json"
    modified = path.stat().st_mtime_ns
    # The same game in another order of the month's list: the content, and its ETag, differ.
    substitute.months["2026-11"] = [game_at(1), game_at(1)]

    collection.sync.check()

    assert path.stat().st_mtime_ns == modified
    assert [name for name, _ in collection.events.take()] == ["sync_status"]


# A game that the user sends from its page (finished game import specification 4.2, point 7).


class SendingSynchronization:
    """A synchronisation that prepares each game with an opening and announces what it did."""

    def __init__(self, config_data, substitute, passing, tmp_path) -> None:
        self.store = GameStore(tmp_path)
        self.feed = GameFeed()
        self.events = self.feed.subscribe()
        # What `before_announcing` was given, and what had been given when the queue was woken.
        self.first: list[str] = []
        self.woken: list[list[str]] = []
        settings = ChessComConfig(**config_data["chess_com"])
        self.sync = Synchronization(
            settings,
            ChessCom(settings, transport=httpx.MockTransport(substitute), clock=passing.clock),
            self.store,
            self.feed,
            range_days=lambda: 1,
            clock=passing.clock,
            now=passing.now,
            prepare=lambda game: game.model_copy(update={"opening_id": "english"}),
            on_new_games=lambda: self.woken.append(list(self.first)),
        )

    def add(self, game: dict) -> bool:
        [sent] = select_games([game], USERNAME).games
        return self.sync.add_game(
            sent, before_announcing=lambda stored: self.first.append(stored.uuid)
        )


@pytest.fixture
def sending(config_data, substitute, passing, tmp_path) -> SendingSynchronization:
    return SendingSynchronization(config_data, substitute, passing, tmp_path)


def test_a_sent_game_is_stored_prepared_and_announced_before_the_queue_is_woken(sending):
    assert sending.add(game_at(1)) is True

    [stored] = sending.store.games()
    assert stored.opening_id == "english"
    [(name, data)] = sending.events.take()
    assert (name, data["uuid"], data["opening_id"]) == ("game_added", stored.uuid, "english")
    assert sending.woken == [[stored.uuid]]


def test_a_sent_game_brings_the_short_interval_back(sending, passing):
    passing.pass_(IDLE_AFTER)
    sending.sync.check()
    assert sending.sync.seconds_until_due() == 300

    sending.add(game_at(1))
    passing.pass_(300)
    sending.sync.check()

    assert sending.sync.seconds_until_due() == 20


def test_a_game_that_is_sent_again_is_no_news(sending, passing):
    sending.add(game_at(1))
    sending.events.take()
    sending.woken.clear()
    passing.pass_(IDLE_AFTER)
    sending.sync.check()
    sending.events.take()
    sending.woken.clear()

    assert sending.add(game_at(1)) is False

    assert sending.events.take() == []
    assert sending.woken == []
    # Not a new game: the interval stays long.
    assert sending.sync.seconds_until_due() == 300


def test_a_sent_game_does_not_count_as_new_in_the_status_of_a_check(sending, substitute):
    sending.add(game_at(1))
    substitute.months["2026-11"] = [game_at(1)]

    sending.sync.check()

    # The archive brought the same game: nothing is new, nothing is replaced.
    assert sending.sync.status().added == 0
    assert [game.uuid for game in sending.store.games()] == uuids(1)


def test_a_failed_store_of_a_sent_game_raises_and_announces_nothing(sending, monkeypatch):
    def refuse(games):
        raise DataFileError("not stored")

    monkeypatch.setattr(sending.store, "add", refuse)

    with pytest.raises(DataFileError):
        sending.add(game_at(1))

    assert sending.events.take() == []
    assert sending.woken == []


# The accuracies of chess.com for the months that were collected without them
# (game accuracy specification 4.2, point 5, and 6).

ACCURACIES = {"white": 63.44, "black": 86.16}
# The months of `collected_without_accuracies`, newest first.
WITH_GAMES = ["2026-11", "2026-10", "2026-08"]


def collected_without_accuracies(substitute, tmp_path) -> None:
    """Games of three months, stored as before the accuracies were read, with the state of
    their synchronisation: the ended months complete. The archives now give accuracies.
    """
    entries = [game_at(1), in_month(2, 10), in_month(3, 8)]
    GameStore(tmp_path).add(select_games(entries, USERNAME).games)
    record = {"etag": 'W/"old"', "checked_at": "2026-11-10T08:00:00Z", "problem": None}
    state = {
        "schema_version": 2,
        "months": {month: record | {"completed": month != "2026-11"} for month in WITH_GAMES},
        "last": None,
    }
    (tmp_path / "games" / "sync.json").write_text(json.dumps(state), encoding="utf-8")
    for month, entry in zip(WITH_GAMES, entries, strict=True):
        substitute.months[month] = [entry | {"accuracies": ACCURACIES}]


def asked_by_a_backfill(collection, substitute) -> list[str]:
    """The months asked for until no month is left to read in this run, without a pause."""
    before = len(substitute.asked_months())
    while (wait := collection.sync.backfill_next_month()) is not None:
        assert wait == 0
    return substitute.asked_months()[before:]


def accuracies_by_month(collection) -> dict[str, dict | None]:
    return {
        f"{datetime.fromtimestamp(game.end_time, UTC):%Y-%m}": game.summary().model_dump()[
            "chess_com_accuracy"
        ]
        for game in collection.store.games()
    }


def test_the_first_start_reads_every_month_that_has_games_also_an_ended_one(
    run, substitute, tmp_path
):
    collected_without_accuracies(substitute, tmp_path)
    collection = run()
    for game in collection.store.games():
        ready = GameAnalysis(state="ready", depth=16)
        collection.store.change(game, lambda stored: stored.model_copy(update={"analysis": ready}))

    assert asked_by_a_backfill(collection, substitute) == WITH_GAMES

    assert accuracies_by_month(collection) == dict.fromkeys(WITH_GAMES, ACCURACIES)
    assert [game.analysis.depth for game in collection.store.games()] == [16, 16, 16]
    # Not by their ETags, which would bring no games.
    assert not any("If-None-Match" in request.headers for request in substitute.requests)
    events = collection.events.take()
    assert [(name, data["chess_com_accuracy"]) for name, data in events] == [
        ("analysis_progress", ACCURACIES)
    ] * 3


def test_a_later_start_reads_no_month_again(run, substitute, tmp_path):
    collected_without_accuracies(substitute, tmp_path)
    asked_by_a_backfill(run(), substitute)
    sent = len(substitute.requests)

    restarted = run()

    assert restarted.sync.backfill_next_month() is None
    assert len(substitute.requests) == sent


@pytest.mark.parametrize(
    "reply",
    [
        httpx.ConnectError("no network"),
        httpx.Response(500),
        httpx.Response(200, json={"games": None}),
    ],
    ids=["offline", "status 500", "unexpected shape"],
)
def test_a_month_that_is_not_given_is_read_after_the_next_start_alone(
    reply, run, substitute, tmp_path, caplog
):
    collected_without_accuracies(substitute, tmp_path)
    substitute.month_replies["2026-10"] = reply
    collection = run()

    assert asked_by_a_backfill(collection, substitute) == WITH_GAMES

    assert accuracies_by_month(collection) == {
        "2026-11": ACCURACIES,
        "2026-10": None,
        "2026-08": ACCURACIES,
    }
    assert "2026-10" in caplog.text
    for name in ("test-player", "opponent-"):
        assert name not in caplog.text.lower()
    # The status is of the checks and of the fetches that the user asks for.
    assert collection.sync.status().checked_at is None
    del substitute.month_replies["2026-10"]

    restarted = run()

    assert asked_by_a_backfill(restarted, substitute) == ["2026-10"]
    assert accuracies_by_month(restarted) == dict.fromkeys(WITH_GAMES, ACCURACIES)


def test_a_month_whose_games_cannot_be_stored_is_read_again(
    run, substitute, tmp_path, monkeypatch
):
    collected_without_accuracies(substitute, tmp_path)
    collection = run()

    def refuse(games):
        raise DataFileError("not stored")

    monkeypatch.setattr(collection.store, "add", refuse)
    assert asked_by_a_backfill(collection, substitute) == WITH_GAMES

    assert asked_by_a_backfill(run(), substitute) == WITH_GAMES


def test_a_month_that_a_check_read_whole_is_not_read_again(run, substitute, tmp_path):
    substitute.months["2026-11"] = [game_at(1)]
    collection = run()
    collection.sync.check()

    assert asked_by_a_backfill(collection, substitute) == []
    assert asked_by_a_backfill(run(), substitute) == []


def test_a_month_that_a_check_found_unchanged_is_still_read(run, substitute, tmp_path):
    collected_without_accuracies(substitute, tmp_path)
    content = json.dumps({"games": substitute.months["2026-11"]}).encode()
    path = tmp_path / "games" / "sync.json"
    state = json.loads(path.read_text(encoding="utf-8"))
    state["months"]["2026-11"]["etag"] = f'W/"{hashlib.md5(content).hexdigest()}"'
    path.write_text(json.dumps(state), encoding="utf-8")
    collection = run()
    collection.sync.check()
    assert accuracies_by_month(collection)["2026-11"] is None

    assert asked_by_a_backfill(collection, substitute) == WITH_GAMES


def test_after_a_429_nothing_is_read_for_a_minute_and_that_month_waits_for_a_start(
    run, substitute, passing, tmp_path
):
    collected_without_accuracies(substitute, tmp_path)
    substitute.month_replies["2026-10"] = httpx.Response(429)
    collection = run()
    assert collection.sync.backfill_next_month() == 0
    assert collection.sync.backfill_next_month() == 60
    sent = len(substitute.requests)
    # The checks keep the same pause.
    assert collection.sync.seconds_until_due() == 60

    passing.pass_(45)
    assert collection.sync.backfill_next_month() == 15
    assert len(substitute.requests) == sent

    passing.pass_(15)
    del substitute.month_replies["2026-10"]
    assert asked_by_a_backfill(collection, substitute) == ["2026-08"]

    assert asked_by_a_backfill(run(), substitute) == ["2026-10"]


def test_a_pause_that_a_check_ran_into_loses_no_month(run, substitute, passing, tmp_path):
    collected_without_accuracies(substitute, tmp_path)
    collection = run()
    substitute.replies.append(httpx.Response(429))
    collection.sync.check()
    sent = len(substitute.requests)

    assert collection.sync.backfill_next_month() == 60

    assert len(substitute.requests) == sent
    passing.pass_(60)
    assert asked_by_a_backfill(collection, substitute) == WITH_GAMES


def test_an_unknown_user_ends_the_reading_until_the_next_start(run, substitute, tmp_path, caplog):
    collected_without_accuracies(substitute, tmp_path)
    substitute.known_user = False

    assert run().sync.backfill_next_month() is None

    assert len(substitute.requests) == 1
    assert "test-player" not in caplog.text.lower()
    substitute.known_user = True
    assert asked_by_a_backfill(run(), substitute) == WITH_GAMES


def test_a_running_synchronisation_reads_the_months_after_its_first_check(
    run, substitute, tmp_path
):
    collected_without_accuracies(substitute, tmp_path)
    collection = run()

    collection.sync.start()
    wait_for(lambda: None not in accuracies_by_month(collection).values())
    collection.sync.close()

    # The check, which finds the current month changed, has read it for the backfill too.
    assert substitute.asked_months() == WITH_GAMES


def test_a_check_that_falls_due_does_not_wait_for_the_other_months(
    config_data, substitute, passing, tmp_path
):
    collected_without_accuracies(substitute, tmp_path)

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/2026/10"):
            collection.sync.request_check()
        return substitute(request)

    collection = Collection(config_data, answer, passing, tmp_path)

    collection.sync.start()
    wait_for(lambda: None not in accuracies_by_month(collection).values())
    collection.sync.close()

    assert substitute.asked_months() == ["2026-11", "2026-10", "2026-11", "2026-08"]


def test_a_check_that_fails_unexpectedly_does_not_end_the_reading(
    run, substitute, tmp_path, caplog
):
    collected_without_accuracies(substitute, tmp_path)
    substitute.replies.append(RuntimeError("opponent-1 says hello"))
    collection = run()

    collection.sync.start()
    wait_for(lambda: None not in accuracies_by_month(collection).values())
    collection.sync.close()

    assert "RuntimeError" in caplog.text
    assert "opponent-1" not in caplog.text


def test_a_stop_does_not_wait_for_the_pause_after_a_429(run, substitute, tmp_path):
    collected_without_accuracies(substitute, tmp_path)
    substitute.month_replies["2026-10"] = httpx.Response(429)
    collection = run()
    collection.sync.start()
    wait_for(lambda: "2026-10" in substitute.asked_months())

    asked = time.monotonic()
    collection.sync.close()

    assert time.monotonic() - asked < 2
    assert substitute.asked_months() == ["2026-11", "2026-10"]

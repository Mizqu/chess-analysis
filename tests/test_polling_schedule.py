"""When the collection of games asks chess.com again (specification 4.8 and chapter 5)."""

import pytest

from chess_analysis.game_collection.schedule import PollingSchedule

POLL = 20
IDLE_POLL = 300
IDLE_AFTER = 30 * 60


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def schedule(clock) -> PollingSchedule:
    return PollingSchedule(poll=POLL, idle_poll=IDLE_POLL, idle_after=IDLE_AFTER, clock=clock)


def check(schedule: PollingSchedule, *, new_games: bool = False) -> None:
    """A check that takes no time."""
    schedule.begin_check()
    if new_games:
        schedule.new_games_arrived()
    schedule.end_check()


def wait_out(schedule: PollingSchedule, clock: Clock) -> float:
    """Let the time to the next check pass and return it."""
    wait = schedule.seconds_until_due()
    clock.now += wait
    return wait


def check_until(schedule: PollingSchedule, clock: Clock, moment: float) -> None:
    """Checks that find nothing, each when it is due, up to `moment`."""
    while clock.now + schedule.seconds_until_due() < moment:
        wait_out(schedule, clock)
        check(schedule)


def test_the_first_check_is_due_at_once(schedule):
    assert schedule.seconds_until_due() == 0


def test_checks_follow_each_other_after_the_short_interval(schedule, clock):
    check(schedule)

    assert schedule.seconds_until_due() == POLL
    clock.now += 5
    assert schedule.seconds_until_due() == POLL - 5
    clock.now += POLL
    assert schedule.seconds_until_due() == 0


def test_the_interval_counts_from_the_end_of_the_check(schedule, clock):
    schedule.begin_check()
    clock.now += 7
    schedule.end_check()

    assert schedule.seconds_until_due() == POLL


@pytest.mark.parametrize(
    ("seconds_without_a_new_game", "interval"),
    [(IDLE_AFTER - 1, POLL), (IDLE_AFTER, IDLE_POLL), (IDLE_AFTER + 3600, IDLE_POLL)],
)
def test_the_interval_grows_after_the_idle_time_without_a_new_game(
    seconds_without_a_new_game, interval, schedule, clock
):
    clock.now += seconds_without_a_new_game
    check(schedule)

    assert schedule.seconds_until_due() == interval


def test_a_new_game_brings_the_short_interval_back(schedule, clock):
    check_until(schedule, clock, clock.now + IDLE_AFTER + 2 * IDLE_POLL)
    assert wait_out(schedule, clock) == IDLE_POLL

    check(schedule, new_games=True)

    assert schedule.seconds_until_due() == POLL
    # The idle time starts again with the new game.
    check_until(schedule, clock, clock.now + IDLE_AFTER - POLL)
    assert wait_out(schedule, clock) == POLL
    check(schedule)
    clock.now += POLL
    check(schedule)
    assert schedule.seconds_until_due() == IDLE_POLL


def test_asking_for_a_check_makes_it_due_and_brings_the_short_interval_back(schedule, clock):
    clock.now += IDLE_AFTER
    check(schedule)
    assert schedule.seconds_until_due() == IDLE_POLL

    schedule.request_check()

    assert schedule.seconds_until_due() == 0
    check(schedule)
    assert schedule.seconds_until_due() == POLL


def test_a_check_asked_for_during_a_check_follows_it_at_once(schedule):
    schedule.begin_check()
    schedule.request_check()
    schedule.end_check()

    assert schedule.seconds_until_due() == 0
    check(schedule)
    assert schedule.seconds_until_due() == POLL


def test_after_a_pause_the_usual_interval_returns(schedule, clock):
    schedule.begin_check()
    schedule.pause(60)
    schedule.end_check()

    assert wait_out(schedule, clock) == 60
    check(schedule)
    assert schedule.seconds_until_due() == POLL


def test_a_pause_does_not_shorten_a_longer_interval(schedule, clock):
    clock.now += IDLE_AFTER
    schedule.begin_check()
    schedule.pause(60)
    schedule.end_check()

    assert schedule.seconds_until_due() == IDLE_POLL


def test_asking_for_a_check_does_not_cut_a_pause_short(schedule, clock):
    check(schedule)
    schedule.pause(60)
    clock.now += 10

    schedule.request_check()

    assert schedule.seconds_until_due() == 50

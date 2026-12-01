"""When to ask for new games again."""

from collections.abc import Callable


class PollingSchedule:
    """Checks follow each other after `poll` seconds, and after `idle_poll` seconds
    once `idle_after` seconds have passed without a new game.

    A new game, and a check that is asked for, bring the short interval back; a check
    can also be made due at once without that. A pause puts off every check, also
    one asked for. Not safe to share between threads.
    """

    def __init__(
        self, *, poll: float, idle_poll: float, idle_after: float, clock: Callable[[], float]
    ) -> None:
        self._poll = poll
        self._idle_poll = idle_poll
        self._idle_after = idle_after
        self._clock = clock
        self._latest_new_game = clock()
        self._next_check = clock()
        self._paused_until = clock()
        self._requested = False

    def seconds_until_due(self) -> float:
        """How long until the next check; 0 when it is due."""
        due = self._paused_until
        if not self._requested:
            due = max(due, self._next_check)
        return max(0, due - self._clock())

    def begin_check(self) -> None:
        # A check asked for from now on is a further one.
        self._requested = False

    def end_check(self) -> None:
        now = self._clock()
        idle = now - self._latest_new_game >= self._idle_after
        self._next_check = now + (self._idle_poll if idle else self._poll)

    def new_games_arrived(self) -> None:
        self._latest_new_game = self._clock()

    def request_check(self) -> None:
        """Make a check due now and bring the short interval back."""
        self.check_at_once()
        self._latest_new_game = self._clock()

    def check_at_once(self) -> None:
        """Make a check due now, leaving the interval as it is."""
        self._requested = True

    def pause(self, seconds: float) -> None:
        """No check sooner than `seconds` from now."""
        self._paused_until = max(self._paused_until, self._clock() + seconds)

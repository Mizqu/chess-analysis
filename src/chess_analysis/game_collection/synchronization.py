"""Bring new games from chess.com into the collection.

While it runs, the current month (UTC) is asked for again and again as
`PollingSchedule` says, and the previous month too during the first day of a
month. Each check also asks for the months of the range, the last days in which the
games are searched, that are not complete (position games specification 4.4). A
month is complete once it was fetched at least a day after its end. Any month can
be fetched on request. One check or fetch runs at a time.

Once for each month that has games, also a complete one, the whole month is read for
the accuracies that chess.com gives (game accuracy specification 4.2, point 5), unless
a check or fetch has read it whole already. That happens between the checks, one month
at a time. A month that cannot be read waits for the next run of the application.

A game that the user sends from its page arrives by `add_game`, the way an archive
game does.

A game that the archive reports with other data than the stored ones replaces it
(finished game import specification 4.4). That is no new game: the news is an
`analysis_progress` event, as after a change of its analysis.
"""

import logging
import threading
import time
import traceback
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel

from chess_analysis.chess_com import (
    ChessCom,
    ChessComError,
    ChessComRateLimited,
    ChessComUnknownUser,
    Month,
)
from chess_analysis.config import ChessComConfig
from chess_analysis.game_collection.events import AnalysisProgress, GameFeed
from chess_analysis.game_collection.games import Game, select_games
from chess_analysis.game_collection.schedule import PollingSchedule
from chess_analysis.game_collection.storage import (
    GameStore,
    LastCheck,
    MonthRecord,
    Outcome,
    Stored,
)
from chess_analysis.repertoire.storage import DataFileError

# How long a stop waits for a request that is under way.
_STOP_TIMEOUT_SECONDS = 5
_SECONDS_PER_MINUTE = 60
# So long after its end a month may still get games that were played in it.
_SETTLING_TIME = timedelta(hours=24)

_log = logging.getLogger(__name__)


class SyncStatus(BaseModel):
    # Of the latest check or fetch; null before the first one.
    checked_at: datetime | None
    outcome: Outcome | None
    # The number of new games it brought.
    added: int
    # What went wrong, written for the user.
    message: str | None
    # When chess.com is next asked without a request.
    next_check_at: datetime


class MonthImport(BaseModel):
    """What fetching one month brought."""

    # "YYYY-MM".
    month: str
    added: int
    # What was left out, written for the user.
    problem: str | None


def _utc_now() -> datetime:
    return datetime.now(UTC)


class Synchronization:
    """Safe to share between threads.

    `range_days` gives the days of the range as they are chosen now, and raises
    `DataFileError` when they cannot be read. `clock` measures the intervals between
    checks and `now` tells the date. `prepare` completes each game before it is
    stored, and `on_new_games` is called after a check or fetch that stored or
    replaced some.
    `start` begins the periodic checks, and the reading for the accuracies, and `close`
    ends them.
    """

    def __init__(
        self,
        settings: ChessComConfig,
        client: ChessCom,
        store: GameStore,
        feed: GameFeed,
        *,
        range_days: Callable[[], int],
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = _utc_now,
        prepare: Callable[[Game], Game] = lambda game: game,
        on_new_games: Callable[[], None] = lambda: None,
    ) -> None:
        self._range_days = range_days
        self._prepare = prepare
        self._on_new_games = on_new_games
        self._username = settings.username
        self._client = client
        self._store = store
        self._feed = feed
        self._now = now
        self._schedule = PollingSchedule(
            poll=settings.poll_seconds,
            idle_poll=settings.idle_poll_seconds,
            idle_after=settings.idle_after_minutes * _SECONDS_PER_MINUTE,
            clock=clock,
        )
        self._state = store.sync_state()
        self._user_verified = False
        # The months still to read for their accuracies in this run, newest first;
        # null until they are looked up.
        self._without_accuracies: list[Month] | None = None
        # Held for a whole check or fetch.
        self._importing = threading.Lock()
        # Guards the schedule and the state, which are read while an import runs.
        self._guard = threading.Lock()
        self._wake = threading.Event()
        self._stopping = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        # A daemon, so that a request without an answer does not keep the application open.
        self._thread = threading.Thread(target=self._keep_checking, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._stopping.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(_STOP_TIMEOUT_SECONDS)

    def status(self) -> SyncStatus:
        with self._guard:
            last = self._state.last
            due = self._schedule.seconds_until_due()
        return SyncStatus(
            checked_at=None if last is None else last.checked_at,
            outcome=None if last is None else last.outcome,
            added=0 if last is None else last.added,
            message=None if last is None else last.message,
            next_check_at=self._now() + timedelta(seconds=due),
        )

    def seconds_until_due(self) -> float:
        with self._guard:
            return self._schedule.seconds_until_due()

    def request_check(self) -> None:
        """Check as soon as possible and return to the short interval."""
        with self._guard:
            self._schedule.request_check()
        self._wake.set()

    def request_range_check(self) -> None:
        """Check as soon as possible because the range changed; the interval stays."""
        with self._guard:
            self._schedule.check_at_once()
        self._wake.set()

    def incomplete_months(self, since: datetime, until: datetime) -> tuple[Month, ...]:
        """The months from `since` to `until` that are not complete, oldest first.

        Those are the months that may still lack games. Both times have their zone.
        """
        with self._guard:
            records = self._state.months
        return tuple(
            month
            for month in Month.overlapping(since, until)
            if (record := records.get(str(month))) is None or not record.completed
        )

    def check(self) -> None:
        """Ask for what is new in the months to check; the status tells how it went."""
        with self._importing:
            with self._guard:
                self._schedule.begin_check()
            try:
                added, replaced = self._check_months()
            finally:
                with self._guard:
                    self._schedule.end_check()
        self._publish_status()
        self._announce(added, replaced)

    def fetch_month(self, month: Month) -> MonthImport:
        """Add the games of the month. Raises `ChessComError` or `DataFileError`."""
        try:
            with self._importing:
                try:
                    imported, replaced = self._import(month, only_changes=False)
                except (ChessComError, DataFileError) as error:
                    self._conclude(0, [self._note_failure(month, error)])
                    raise
                self._conclude(
                    imported.added,
                    [] if imported.problem is None else [imported.problem],
                    # A game of an older month has not just been played.
                    new_games_arrived=imported.added > 0 and month == Month.of(self._now()),
                )
        finally:
            self._publish_status()
        self._announce(imported.added, replaced)
        return imported

    def backfill_next_month(self) -> float | None:
        """Read one month that has games and has not been read for their accuracies.

        Returns the seconds after which to call again for the next month, which is the
        pause after a 429, or None when no month is left to read in this run. Nothing is
        sent during that pause. The status of the checks stays as it is.
        """
        with self._importing:
            pending = self._months_without_accuracies()
            if not pending:
                return None
            if (pause := self._client.pause_seconds()) > 0:
                return pause
            # Taken off first: whatever happens, this run asks for the month once.
            month = pending.pop(0)
            added = replaced = 0
            try:
                imported, replaced = self._import(month, only_changes=False)
            except (ChessComError, DataFileError) as error:
                self._note_failure(month, error)
                if isinstance(error, ChessComUnknownUser):
                    # chess.com would not give a further month either.
                    pending.clear()
            else:
                added = imported.added
                self._save_state()
        self._announce(added, replaced)
        return self._client.pause_seconds() if pending else None

    def add_game(
        self, game: Game, *, before_announcing: Callable[[Game], None] = lambda game: None
    ) -> bool:
        """Store a game that the user sent and tell of it; whether it is new.

        The game is prepared and published like one of the archive, and a new one brings
        back the short interval between checks. `before_announcing` is called with the
        stored game before the analysis is woken. Raises `DataFileError`.
        """
        stored = self._store.add([self._prepare(game)])
        self._publish_stored(stored)
        with self._guard:
            if stored.added:
                self._schedule.new_games_arrived()
        for kept in stored.added or stored.replaced:
            before_announcing(kept)
        self._announce(len(stored.added), len(stored.replaced))
        return bool(stored.added)

    def _months_without_accuracies(self) -> list[Month]:
        """What is left of the months to read in this run; looked up on the first use."""
        if self._without_accuracies is None:
            stored = self._store.months_with_games()
            with self._guard:
                records = self._state.months
            self._without_accuracies = [
                month
                for month in reversed(stored)
                if (record := records.get(str(month))) is None or not record.accuracies_read
            ]
        return self._without_accuracies

    def _keep_checking(self) -> None:
        # What `backfill_next_month` returned last; null once no month is left to read.
        backfill_in: float | None = 0
        while not self._stopping.is_set():
            if self.seconds_until_due() <= 0:
                self._guarded(self.check)
                continue
            # One month between two looks at the schedule: no check waits for the rest.
            if backfill_in is not None:
                # After a failure that nothing expected, the months wait for the next
                # run, so that a lasting one does not spin.
                backfill_in = self._guarded(self.backfill_next_month)
            wait = self.seconds_until_due()
            if backfill_in is not None:
                wait = min(wait, backfill_in)
            if wait > 0:
                self._wake.wait(wait)
                self._wake.clear()

    def _guarded[Result](self, work: Callable[[], Result]) -> Result | None:
        """Do `work`; a failure is logged, gives None and leaves the checks going."""
        try:
            return work()
        except Exception as error:
            # Without the message, which could repeat what chess.com sent.
            _log.error(
                "Synchronizacja partii nie powiodła się (%s)\n%s",
                type(error).__name__,
                "".join(traceback.format_tb(error.__traceback__)),
            )
            return None

    def _check_months(self) -> tuple[int, int]:
        """Import what is new in the months to check.

        Returns the number of new games and of the games that were replaced.
        """
        today = self._now()
        # Where a game that has just been played can be.
        recent = [Month.of(today)]
        if today.day == 1:
            recent.append(recent[0].previous())
        added = 0
        replaced = 0
        added_recently = 0
        problems = []
        # The recent months go first, so that no older one holds them up.
        for month in [*recent, *self._older_months_of_range(today, recent)]:
            if self._stopping.is_set():
                return added, replaced
            try:
                imported, replaced_here = self._import(month, only_changes=True)
            except (ChessComError, DataFileError) as error:
                problems.append(self._note_failure(month, error))
                if isinstance(error, (ChessComRateLimited, ChessComUnknownUser)):
                    # chess.com would not give a further month either.
                    break
            else:
                added += imported.added
                replaced += replaced_here
                if month in recent:
                    added_recently += imported.added
                if imported.problem is not None:
                    problems.append(imported.problem)
        # A game of an older month has not just been played.
        self._conclude(added, problems, new_games_arrived=added_recently > 0)
        return added, replaced

    def _older_months_of_range(self, today: datetime, recent: list[Month]) -> list[Month]:
        """The other months of the range that are not complete, newest first."""
        try:
            days = self._range_days()
        except DataFileError as error:
            _log.warning("Nie pobrano starszych miesięcy zasięgu: %s", error)
            return []
        incomplete = self.incomplete_months(today - timedelta(days=days), today)
        return [month for month in reversed(incomplete) if month not in recent]

    def _import(self, month: Month, *, only_changes: bool) -> tuple[MonthImport, int]:
        """Bring the month into the collection; `only_changes` skips a known content.

        Returns what it brought and the number of games that it replaced.
        """
        if not self._user_verified:
            self._client.verify_player()
            self._user_verified = True
        with self._guard:
            record = self._state.months.get(str(month))
        etag = record.etag if only_changes and record is not None else None
        # Before the request: what it brings is no newer than this.
        asked_at = self._now()
        archive = self._client.month_archive(month, etag)
        if archive is None:
            # What was left out of the unchanged content still is.
            self._remember(month, record.etag, record.problem, fetched_at=asked_at)
            return MonthImport(month=str(month), added=0, problem=record.problem), 0
        selected = select_games(archive.games, self._username)
        stored = self._store.add(self._prepare(game) for game in selected.games)
        problem = None
        if selected.unreadable:
            problem = (
                f"Pominięte partie o nieoczekiwanym kształcie w miesiącu {month}: "
                f"{selected.unreadable}."
            )
        # After the games: an ETag is kept, and a month completed or counted as read for
        # its accuracies, only for games that are stored.
        self._remember(month, archive.etag, problem, fetched_at=asked_at, whole=True)
        self._publish_stored(stored)
        return (
            MonthImport(month=str(month), added=len(stored.added), problem=problem),
            len(stored.replaced),
        )

    def _publish_stored(self, stored: Stored) -> None:
        for game in stored.added:
            self._feed.publish("game_added", game.summary().model_dump(mode="json"))
        for game in stored.replaced:
            # What the list and the review of the game show: its state of analysis.
            fields = {
                "uuid", "analysis_state", "error_counts", "accuracy", "chess_com_accuracy"
            }
            progress = AnalysisProgress(**game.summary().model_dump(include=fields))
            self._feed.publish("analysis_progress", progress.model_dump(mode="json"))

    def _note_failure(self, month: Month, error: Exception) -> str:
        """Account for a month that could not be imported and return the reason."""
        # One message names the user, which a log must not.
        reason = type(error).__name__ if isinstance(error, ChessComUnknownUser) else error
        _log.warning("Nie pobrano partii z miesiąca %s: %s", month, reason)
        with self._guard:
            if isinstance(error, ChessComRateLimited):
                self._schedule.pause(error.retry_after)
            known = self._state.months.get(str(month))
        if known is None:
            self._remember(month, None, None)
        else:
            self._remember(month, known.etag, known.problem)
        return str(error)

    def _remember(
        self,
        month: Month,
        etag: str | None,
        problem: str | None,
        *,
        fetched_at: datetime | None = None,
        whole: bool = False,
    ) -> None:
        """Record what asking for the month brought.

        `fetched_at` is when the request for it went out, if it was answered with the
        month; without it the month is no nearer to being complete. `whole` says that
        the answer had the games, not only that they are unchanged.
        """
        checked_at = self._now()
        completes = fetched_at is not None and month < Month.of(fetched_at - _SETTLING_TIME)
        with self._guard:
            known = self._state.months.get(str(month))
            record = MonthRecord(
                etag=etag,
                checked_at=checked_at,
                problem=problem,
                completed=completes or (known is not None and known.completed),
                accuracies_read=whole or (known is not None and known.accuracies_read),
            )
            months = {**self._state.months, str(month): record}
            self._state = self._state.model_copy(update={"months": months})

    def _conclude(
        self, added: int, problems: list[str], *, new_games_arrived: bool = False
    ) -> None:
        """Record how a check or fetch ended."""
        if problems:
            outcome: Outcome = "error"
        else:
            outcome = "new_games" if added else "unchanged"
        last = LastCheck(
            checked_at=self._now(),
            outcome=outcome,
            added=added,
            # Two months can fail for the same reason.
            message=" ".join(dict.fromkeys(problems)) or None,
        )
        with self._guard:
            if new_games_arrived:
                self._schedule.new_games_arrived()
            self._state = self._state.model_copy(update={"last": last})
        self._save_state()

    def _save_state(self) -> None:
        """Store the state, during a check, fetch or reading for accuracies."""
        with self._guard:
            state = self._state
        try:
            self._store.save_sync_state(state)
        except DataFileError as error:
            _log.warning("%s", error)

    def _announce(self, added: int, replaced: int) -> None:
        # After the events of the import, so that no news of a game goes before them.
        # A replaced game may be back in the queue.
        if added or replaced:
            self._on_new_games()

    def _publish_status(self) -> None:
        self._feed.publish("sync_status", self.status().model_dump(mode="json"))

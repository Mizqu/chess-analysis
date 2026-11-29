"""Bring new games from chess.com into the collection.

While it runs, the current month (UTC) is asked for again and again as
`PollingSchedule` says, and the previous month too during the first day of a
month. Any month can be fetched on request. One check or fetch runs at a time.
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
from chess_analysis.game_collection.events import GameFeed
from chess_analysis.game_collection.games import Game, select_games
from chess_analysis.game_collection.schedule import PollingSchedule
from chess_analysis.game_collection.storage import (
    GameStore,
    LastCheck,
    MonthRecord,
    Outcome,
)
from chess_analysis.repertoire.storage import DataFileError

# How long a stop waits for a request that is under way.
_STOP_TIMEOUT_SECONDS = 5
_SECONDS_PER_MINUTE = 60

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

    `clock` measures the intervals between checks and `now` tells the date.
    `prepare` completes each game before it is stored, and `on_new_games` is
    called after a check or fetch that stored some. `start` begins the periodic
    checks and `close` ends them.
    """

    def __init__(
        self,
        settings: ChessComConfig,
        client: ChessCom,
        store: GameStore,
        feed: GameFeed,
        *,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = _utc_now,
        prepare: Callable[[Game], Game] = lambda game: game,
        on_new_games: Callable[[], None] = lambda: None,
    ) -> None:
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

    def check(self) -> None:
        """Ask for what is new in the current month; the status tells how it went."""
        with self._importing:
            with self._guard:
                self._schedule.begin_check()
            try:
                added = self._check_months()
            finally:
                with self._guard:
                    self._schedule.end_check()
        self._publish_status()
        self._announce(added)

    def fetch_month(self, month: Month) -> MonthImport:
        """Add the games of the month. Raises `ChessComError` or `DataFileError`."""
        try:
            with self._importing:
                try:
                    imported = self._import(month, only_changes=False)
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
        self._announce(imported.added)
        return imported

    def _keep_checking(self) -> None:
        while not self._stopping.is_set():
            if (wait := self.seconds_until_due()) > 0:
                self._wake.wait(wait)
                self._wake.clear()
                continue
            try:
                self.check()
            except Exception as error:
                # Without the message, which could repeat what chess.com sent.
                _log.error(
                    "Synchronizacja partii nie powiodła się (%s)\n%s",
                    type(error).__name__,
                    "".join(traceback.format_tb(error.__traceback__)),
                )

    def _check_months(self) -> int:
        """Import what is new in the watched months and return the number of new games."""
        today = self._now()
        months = [Month.of(today)]
        if today.day == 1:
            months.append(months[0].previous())
        added = 0
        problems = []
        for month in months:
            if self._stopping.is_set():
                return added
            try:
                imported = self._import(month, only_changes=True)
            except (ChessComError, DataFileError) as error:
                problems.append(self._note_failure(month, error))
            else:
                added += imported.added
                if imported.problem is not None:
                    problems.append(imported.problem)
        self._conclude(added, problems, new_games_arrived=added > 0)
        return added

    def _import(self, month: Month, *, only_changes: bool) -> MonthImport:
        """Bring the month into the collection; `only_changes` skips a known content."""
        if not self._user_verified:
            self._client.verify_player()
            self._user_verified = True
        with self._guard:
            record = self._state.months.get(str(month))
        etag = record.etag if only_changes and record is not None else None
        archive = self._client.month_archive(month, etag)
        if archive is None:
            # What was left out of the unchanged content still is.
            self._remember(month, record.etag, record.problem)
            return MonthImport(month=str(month), added=0, problem=record.problem)
        selected = select_games(archive.games, self._username)
        added = self._store.add(self._prepare(game) for game in selected.games)
        problem = None
        if selected.unreadable:
            problem = (
                f"Pominięte partie o nieoczekiwanym kształcie w miesiącu {month}: "
                f"{selected.unreadable}."
            )
        # After the games: an ETag is kept only for games that are stored.
        self._remember(month, archive.etag, problem)
        for game in added:
            self._feed.publish("game_added", game.summary().model_dump(mode="json"))
        return MonthImport(month=str(month), added=len(added), problem=problem)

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

    def _remember(self, month: Month, etag: str | None, problem: str | None) -> None:
        record = MonthRecord(etag=etag, checked_at=self._now(), problem=problem)
        with self._guard:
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
            state = self._state
        try:
            self._store.save_sync_state(state)
        except DataFileError as error:
            _log.warning("%s", error)

    def _announce(self, added: int) -> None:
        # After the events of the import, so that no news of a game goes before them.
        if added:
            self._on_new_games()

    def _publish_status(self) -> None:
        self._feed.publish("sync_status", self.status().model_dump(mode="json"))

"""Keep the games and the state of their synchronisation in the data directory.

The games that ended in one month (UTC) share a file. The collection only grows:
a stored game is never replaced by one from chess.com, only completed with what
the application finds out about it, and a file that cannot be read is never
written over. Each file is a data document, so every write replaces it in one step.
"""

import logging
import threading
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from chess_analysis.chess_com import Month
from chess_analysis.data_documents import DataDocument
from chess_analysis.game_collection.games import Game
from chess_analysis.repertoire.storage import DataFileError

_DIRECTORY = "games"
_MONTH_FILES = "[0-9][0-9][0-9][0-9]-[0-9][0-9].json"
_SYNC_FILE = "sync.json"
# Of a month file. Version 2 added the categories brilliant, great and excellent, and
# the version of the rules that gave the categories of an analysis.
_GAMES_SCHEMA_VERSION = 2
_EARLIER_GAMES_SCHEMA_VERSION = 1
# Of the state of the synchronisation. Version 2 added which months are complete.
_SYNC_SCHEMA_VERSION = 2
_EARLIER_SYNC_SCHEMA_VERSION = 1

Outcome = Literal["new_games", "unchanged", "error"]

_log = logging.getLogger(__name__)


class MonthRecord(BaseModel):
    """What is known about a month's archive from asking for it."""

    model_config = ConfigDict(frozen=True)

    # Of the content that has been taken into the collection.
    etag: str | None
    checked_at: datetime
    # What was left out of that content, written for the user.
    problem: str | None
    # The month was fetched late enough after its end to lack no game. Absent from
    # a file of version 1, so none of its months is complete.
    completed: bool = False


class LastCheck(BaseModel):
    model_config = ConfigDict(frozen=True)

    checked_at: datetime
    outcome: Outcome
    # The number of new games.
    added: int
    # What went wrong, written for the user.
    message: str | None


class SyncState(BaseModel):
    model_config = ConfigDict(frozen=True)

    # By month, "YYYY-MM".
    months: dict[str, MonthRecord] = {}
    last: LastCheck | None = None


class _MonthFile(BaseModel):
    schema_version: Literal[_EARLIER_GAMES_SCHEMA_VERSION, _GAMES_SCHEMA_VERSION]
    games: list[Game]


class _SyncFile(SyncState):
    schema_version: Literal[_EARLIER_SYNC_SCHEMA_VERSION, _SYNC_SCHEMA_VERSION]


class GameStore:
    """Safe to share between threads.

    Each month has a file of its own. Raises `DataFileError` when a stored file has
    an unknown schema version; the methods raise it when a file cannot be used.
    """

    def __init__(self, data_dir: Path) -> None:
        self._directory = data_dir / _DIRECTORY
        # By path. A file has one document, whose lock all its users share.
        self._months: dict[Path, DataDocument[_MonthFile]] = {}
        self._month_documents = threading.Lock()
        self._sync = DataDocument(
            self._directory / _SYNC_FILE,
            _SyncFile,
            version=_SYNC_SCHEMA_VERSION,
            earlier_versions=(_EARLIER_SYNC_SCHEMA_VERSION,),
        )
        for path in self._month_files():
            self._month(path)

    def games(self, *, since: datetime | None = None) -> list[Game]:
        """Every game, newest first; the games of an unreadable file are left out.

        With `since`, a time with its zone, only the games that ended then or later,
        and no file of an earlier month is read.
        """
        paths = self._month_files()
        if since is not None:
            first = str(Month.of(since.astimezone(UTC)))
            paths = [path for path in paths if path.stem >= first]
        found = []
        for path in paths:
            try:
                found.extend(_games(self._month(path)))
            except DataFileError as error:
                _log.warning("%s", error)
        if since is not None:
            found = [game for game in found if game.end_time >= since.timestamp()]
        return sorted(found, key=lambda game: game.end_time, reverse=True)

    def game(self, uuid: str) -> Game | None:
        return next((game for game in self.games() if game.uuid == uuid), None)

    def add(self, games: Iterable[Game]) -> list[Game]:
        """Store those of `games` that are not stored yet and return them, oldest first.

        Raises `DataFileError`.
        """
        by_file: dict[Path, list[Game]] = {}
        for game in sorted(games, key=lambda game: game.end_time):
            by_file.setdefault(self._file_of(game), []).append(game)
        added = []
        for path, candidates in by_file.items():
            document = self._month(path)
            # Held from reading to writing, so that no change of the file is lost.
            with document.changing():
                stored = _games(document)
                known = {game.uuid for game in stored}
                new = []
                for game in candidates:
                    if game.uuid not in known:
                        known.add(game.uuid)
                        new.append(game)
                if new:
                    _save(document, stored + new)
                    added.extend(new)
        return added

    def change(self, game: Game, change: Callable[[Game], Game]) -> Game | None:
        """Replace the stored `game` with `change` of it and return the new one.

        `change` receives the game as stored now and must not use the store, which
        holds the lock of the game's file meanwhile. None when the game is not
        stored. Raises `DataFileError`.
        """
        document = self._month(self._file_of(game))
        # Held from reading to writing, so that no game or change of the file is lost.
        with document.changing():
            games = _games(document)
            for index, stored in enumerate(games):
                if stored.uuid == game.uuid:
                    games[index] = change(stored)
                    if games[index] != stored:
                        _save(document, games)
                    return games[index]
        return None

    def change_all(self, change: Callable[[Game], Game]) -> None:
        """Replace every stored game with `change` of it, writing the files that differ.

        `change` must not use the store. A file that cannot be read or written is
        left as it is, with a log entry.
        """
        for path in self._month_files():
            try:
                document = self._month(path)
                with document.changing():
                    games = _games(document)
                    changed = [change(game) for game in games]
                    if changed != games:
                        _save(document, changed)
            except DataFileError as error:
                _log.warning("%s", error)

    def sync_state(self) -> SyncState:
        """The stored state; an unreadable file counts as none, and is replaced later."""
        try:
            stored = self._sync.read()
        except DataFileError as error:
            _log.warning("Pominięto nieczytelny stan synchronizacji: %s", error)
            return SyncState()
        if stored is None:
            return SyncState()
        return SyncState(months=stored.months, last=stored.last)

    def save_sync_state(self, state: SyncState) -> None:
        """Raises `DataFileError`."""
        self._sync.write(
            _SyncFile(schema_version=_SYNC_SCHEMA_VERSION, months=state.months, last=state.last)
        )

    def _month_files(self) -> list[Path]:
        return sorted(self._directory.glob(_MONTH_FILES))

    def _file_of(self, game: Game) -> Path:
        month = Month.of(datetime.fromtimestamp(game.end_time, UTC))
        return self._directory / f"{month}.json"

    def _month(self, path: Path) -> DataDocument[_MonthFile]:
        """The document of a month file, opened when first used. Raises `DataFileError`."""
        with self._month_documents:
            document = self._months.get(path)
            if document is None:
                document = DataDocument(
                    path,
                    _MonthFile,
                    version=_GAMES_SCHEMA_VERSION,
                    earlier_versions=(_EARLIER_GAMES_SCHEMA_VERSION,),
                )
                self._months[path] = document
        return document


def _games(document: DataDocument[_MonthFile]) -> list[Game]:
    """The games of a month file; none when there is no file. Raises `DataFileError`."""
    stored = document.read()
    return [] if stored is None else stored.games


def _save(document: DataDocument[_MonthFile], games: list[Game]) -> None:
    """Replace the games of a month file. Raises `DataFileError`."""
    document.write(_MonthFile(schema_version=_GAMES_SCHEMA_VERSION, games=games))

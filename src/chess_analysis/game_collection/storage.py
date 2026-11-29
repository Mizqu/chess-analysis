"""Keep the games and the state of their synchronisation in the data directory.

The games that ended in one month (UTC) share a file. The collection only grows:
a stored game is never replaced by one from chess.com, only completed with what
the application finds out about it, and a file that cannot be read is never
written over. Every write replaces its file in one step.
"""

import json
import logging
import threading
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from chess_analysis.chess_com import Month
from chess_analysis.game_collection.games import Game, describe_problem
from chess_analysis.json_files import write_json
from chess_analysis.repertoire.storage import DataFileError

_DIRECTORY = "games"
_MONTH_FILES = "[0-9][0-9][0-9][0-9]-[0-9][0-9].json"
_SYNC_FILE = "sync.json"
_GAMES_SCHEMA_VERSION = 1
_SYNC_SCHEMA_VERSION = 1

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
    schema_version: Literal[_GAMES_SCHEMA_VERSION]
    games: list[Game]


class _SyncFile(SyncState):
    schema_version: Literal[_SYNC_SCHEMA_VERSION]


class GameStore:
    """Safe to share between threads."""

    def __init__(self, data_dir: Path) -> None:
        self._directory = data_dir / _DIRECTORY
        # Windows cannot replace a file while it is open for reading.
        self._files = threading.RLock()

    def require_known_versions(self) -> None:
        """Raise `DataFileError` for a file whose schema version is not known."""
        expected = {path: _GAMES_SCHEMA_VERSION for path in self._month_files()}
        expected[self._directory / _SYNC_FILE] = _SYNC_SCHEMA_VERSION
        for path, version in expected.items():
            try:
                content = json.loads(self._read(path))
            except (OSError, ValueError):
                # Absent, or unreadable: whoever uses it later says so.
                continue
            if isinstance(content, dict) and content.get("schema_version") != version:
                raise DataFileError(
                    f"Nieznana wersja schema_version w pliku danych {path} "
                    f"(obsługiwana: {version})."
                )

    def games(self) -> list[Game]:
        """Every game, newest first; the games of an unreadable file are left out."""
        found = []
        for path in self._month_files():
            try:
                found.extend(self._month(path))
            except DataFileError as error:
                _log.warning("%s", error)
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
        # Held from reading to writing, so that no change of a file is lost.
        with self._files:
            for path, candidates in by_file.items():
                stored = self._month(path)
                known = {game.uuid for game in stored}
                new = []
                for game in candidates:
                    if game.uuid not in known:
                        known.add(game.uuid)
                        new.append(game)
                if new:
                    self._write_month(path, stored + new)
                    added.extend(new)
        return added

    def change(self, game: Game, change: Callable[[Game], Game]) -> Game | None:
        """Replace the stored `game` with `change` of it and return the new one.

        `change` receives the game as stored now. None when it is not stored.
        Raises `DataFileError`.
        """
        path = self._file_of(game)
        # Held from reading to writing, so that no game or change of the file is lost.
        with self._files:
            games = self._month(path)
            for index, stored in enumerate(games):
                if stored.uuid == game.uuid:
                    games[index] = change(stored)
                    if games[index] != stored:
                        self._write_month(path, games)
                    return games[index]
        return None

    def change_all(self, change: Callable[[Game], Game]) -> None:
        """Replace every stored game with `change` of it, writing the files that differ.

        A file that cannot be read or written is left as it is, with a log entry.
        """
        for path in self._month_files():
            with self._files:
                try:
                    games = self._month(path)
                    changed = [change(game) for game in games]
                    if changed != games:
                        self._write_month(path, changed)
                except DataFileError as error:
                    _log.warning("%s", error)

    def sync_state(self) -> SyncState:
        """The stored state; an unreadable file counts as none, and is replaced later."""
        path = self._directory / _SYNC_FILE
        try:
            stored = _SyncFile.model_validate_json(self._read(path))
        except FileNotFoundError:
            return SyncState()
        except (OSError, ValueError) as error:
            _log.warning(
                "Pominięto nieczytelny stan synchronizacji %s: %s", path, describe_problem(error)
            )
            return SyncState()
        return SyncState(months=stored.months, last=stored.last)

    def save_sync_state(self, state: SyncState) -> None:
        """Raises `DataFileError`."""
        content = _SyncFile(
            schema_version=_SYNC_SCHEMA_VERSION, months=state.months, last=state.last
        )
        with self._files:
            self._write(self._directory / _SYNC_FILE, content)

    def _month_files(self) -> list[Path]:
        return sorted(self._directory.glob(_MONTH_FILES))

    def _file_of(self, game: Game) -> Path:
        month = Month.of(datetime.fromtimestamp(game.end_time, UTC))
        return self._directory / f"{month}.json"

    def _write_month(self, path: Path, games: list[Game]) -> None:
        self._write(path, _MonthFile(schema_version=_GAMES_SCHEMA_VERSION, games=games))

    def _month(self, path: Path) -> list[Game]:
        """The games of a month file; none when there is no file. Raises `DataFileError`."""
        try:
            return _MonthFile.model_validate_json(self._read(path)).games
        except FileNotFoundError:
            return []
        except (OSError, ValueError) as error:
            raise DataFileError(
                f"Nie można odczytać partii z pliku {path}: {describe_problem(error)}"
            ) from None

    def _read(self, path: Path) -> str:
        with self._files:
            return path.read_text(encoding="utf-8")

    def _write(self, path: Path, content: BaseModel) -> None:
        try:
            write_json(path, content.model_dump(mode="json"))
        except OSError as error:
            raise DataFileError(f"Nie można zapisać pliku {path}: {error}") from error

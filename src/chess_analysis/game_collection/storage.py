"""Keep the games and the state of their synchronisation in the data directory.

The games that ended in one month (UTC) share a file. A game is stored once, by its
`uuid`. What chess.com reports about a stored game replaces what is stored, and the
game moves to the file of its month when its end changes (finished game import
specification 4.4); what the application finds out about the game, its opening,
variant and analysis, stays while its moves do. A file that cannot be read is never
written over. Each file is a data document, so every write replaces it in one step.
"""

import logging
import threading
from collections.abc import Callable, Iterable
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from chess_analysis.chess_com import Month
from chess_analysis.data_documents import DataDocument
from chess_analysis.game_analysis.game_moves import same_moves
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
# What the application finds out about a game: it stays when chess.com reports the
# same moves again, and is gone when the moves differ.
_FOUND_OUT = {"opening_id", "variant_key", "variant_split_move", "analysis"}

Outcome = Literal["new_games", "unchanged", "error"]
# What tells one content of a file from another without reading it: its modification
# time, size and file number.
type _FileState = tuple[int, int, int]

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
    # The whole content of the month has been taken in with the accuracies of its
    # games. False where the field is absent, as in a state from before it.
    accuracies_read: bool = False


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


@dataclass(frozen=True)
class Stored:
    """What `GameStore.add` did."""

    # The games that were not stored yet, oldest first.
    added: list[Game]
    # The games that were stored with other data, as they are stored now.
    replaced: list[Game]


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
        # The uuids in each month file, by path, with the state of the file they were
        # read from: an addition reads again only a file that changed since. An entry
        # that two threads race on holds an earlier state, so the file is read again.
        self._uuids: dict[Path, tuple[_FileState, frozenset[str]]] = {}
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

    def months_with_games(self) -> list[Month]:
        """The months in which a stored game ended, oldest first."""
        return sorted({_month_of(game) for game in self.games()})

    def game(self, uuid: str) -> Game | None:
        return next((game for game in self.games() if game.uuid == uuid), None)

    def game_at(self, url: str) -> Game | None:
        """The game with this `url`, as chess.com gives it; None when none is stored."""
        return next((game for game in self.games() if game.url == url), None)

    def add(self, games: Iterable[Game]) -> Stored:
        """Store those of `games` that are not stored yet and replace those whose data differ.

        Of a game with a stored `uuid`, the data that chess.com reports replace the
        stored ones. The opening, variant and analysis stay when the moves are the
        same; when they differ, the game is stored as given: without a variant, and
        with the analysis and the opening that it comes with. A game of another month
        than the stored one moves to the file of its month. A game that does not
        differ leaves its file unwritten. Of games with one `uuid`, the first counts.

        Raises `DataFileError`; then nothing has been written, except that a game that
        moved may still be in the file of its earlier month as well. The next addition
        of that game removes such a copy: a game stays in the file of the month in
        which it ended as given, and its copies in other files go.
        """
        by_file: dict[Path, list[Game]] = {}
        for game in sorted(games, key=lambda game: game.end_time):
            by_file.setdefault(self._file_of(game), []).append(game)
        elsewhere = self._stored_elsewhere(by_file)
        # The files of the months first: a game that moves is in its new file before it
        # leaves the old one.
        others = {path for found in elsewhere.values() for path in found}
        paths = [*by_file, *sorted(others - by_file.keys())]
        result = Stored(added=[], replaced=[])
        with ExitStack() as held:
            documents = {path: self._month(path) for path in paths}
            # In one order, so that two additions cannot wait for each other.
            for path in sorted(paths):
                held.enter_context(documents[path].changing())
            # Held from reading to writing, so that no game or change of a file is lost.
            contents = {path: _games(document) for path, document in documents.items()}
            changed: set[Path] = set()
            for path, candidates in by_file.items():
                for game in candidates:
                    found = elsewhere.get(game.uuid, [])
                    where = _where(game.uuid, (path, *found), contents)
                    if where is None:
                        contents[path].append(game)
                        changed.add(path)
                        result.added.append(game)
                        continue
                    source, index = where
                    # Copies that a move which failed half-way left in other months.
                    for other in found:
                        if other != source and _remove(game.uuid, contents[other]):
                            changed.add(other)
                    stored = contents[source][index]
                    replacement = _replacement(stored, game)
                    if source == path:
                        if replacement is None:
                            continue
                        contents[path][index] = replacement
                    else:
                        del contents[source][index]
                        contents[path].append(stored if replacement is None else replacement)
                        changed.add(source)
                    changed.add(path)
                    if replacement is not None:
                        result.replaced.append(replacement)
            for path in paths:
                if path in changed:
                    self._save(path, contents[path])
        return result

    def _stored_elsewhere(self, by_file: dict[Path, list[Game]]) -> dict[str, list[Path]]:
        """The files that store a game of `by_file` outside the file of its month, by `uuid`.

        Every month file is looked at, also for a game that the file of its month
        stores: a move that failed half-way leaves the game in its earlier month as
        well. A file is read only when it changed since it was last read or written.
        """
        own: dict[str, Path] = {}
        for path, candidates in by_file.items():
            for game in candidates:
                own.setdefault(game.uuid, path)
        found: dict[str, list[Path]] = {}
        for path in self._month_files():
            try:
                stored = self._uuids_in(path)
            except DataFileError as error:
                # A file of `by_file` is raised, with its path, when it is read again
                # under its lock.
                if path not in by_file:
                    _log.warning("%s", error)
                continue
            for uuid in stored & own.keys():
                if own[uuid] != path:
                    found.setdefault(uuid, []).append(path)
        return found

    def _uuids_in(self, path: Path) -> frozenset[str]:
        """The uuids of the games in a month file. Raises `DataFileError`."""
        # Before reading, so that a change made while reading is read next time.
        state = _file_state(path)
        known = self._uuids.get(path)
        if known is not None and state is not None and known[0] == state:
            return known[1]
        uuids = frozenset(game.uuid for game in _games(self._month(path)))
        if state is not None:
            self._uuids[path] = (state, uuids)
        return uuids

    def _save(self, path: Path, games: list[Game]) -> None:
        """Replace the games of a month file, under its lock. Raises `DataFileError`."""
        _save(self._month(path), games)
        state = _file_state(path)
        if state is not None:
            self._uuids[path] = (state, frozenset(game.uuid for game in games))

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
                        self._save(self._file_of(game), games)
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
                        self._save(path, changed)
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
        return self._directory / f"{_month_of(game)}.json"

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


def _month_of(game: Game) -> Month:
    return Month.of(datetime.fromtimestamp(game.end_time, UTC))


def _file_state(path: Path) -> _FileState | None:
    """The modification time, size and file number of `path`; None when it has none."""
    try:
        status = path.stat()
    except OSError:
        return None
    return status.st_mtime_ns, status.st_size, status.st_ino


def _games(document: DataDocument[_MonthFile]) -> list[Game]:
    """The games of a month file; none when there is no file. Raises `DataFileError`."""
    stored = document.read()
    return [] if stored is None else stored.games


def _save(document: DataDocument[_MonthFile], games: list[Game]) -> None:
    """Replace the games of a month file. Raises `DataFileError`."""
    document.write(_MonthFile(schema_version=_GAMES_SCHEMA_VERSION, games=games))


def _where(
    uuid: str, files: Iterable[Path], contents: dict[Path, list[Game]]
) -> tuple[Path, int] | None:
    """The first of `files` that stores the game `uuid`, and its place in it."""
    for path in files:
        if path in contents:
            for index, stored in enumerate(contents[path]):
                if stored.uuid == uuid:
                    return path, index
    return None


def _remove(uuid: str, games: list[Game]) -> bool:
    """Remove the game `uuid` from `games`; whether it was there."""
    kept = [game for game in games if game.uuid != uuid]
    removed = len(kept) < len(games)
    games[:] = kept
    return removed


def _replacement(stored: Game, reported: Game) -> Game | None:
    """The game to store in place of `stored` for what chess.com `reported`; None if none.

    Only a difference outside what the application found out counts.
    """
    if reported.model_dump(exclude=_FOUND_OUT) == stored.model_dump(exclude=_FOUND_OUT):
        return None
    if same_moves(stored.pgn, reported.pgn):
        return reported.model_copy(update={name: getattr(stored, name) for name in _FOUND_OUT})
    return reported

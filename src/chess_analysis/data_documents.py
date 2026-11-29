"""Keep a data file of the user: one JSON document with a `schema_version`.

A document is read and written as a whole, and every write replaces its file in
one step, so a file is either the previous version or the new one.
"""

import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from pydantic import BaseModel

from chess_analysis.json_files import write_json
from chess_analysis.repertoire.storage import DataFileError


class DataDocument[Content: BaseModel]:
    """The file at `path`, holding `content` in its schema version `version`.

    Safe to share between threads. Raises `DataFileError` at once when the file
    states another version, because the application must not start on such data.
    """

    def __init__(self, path: Path, content: type[Content], *, version: int) -> None:
        self._path = path
        self._content = content
        # Windows cannot replace a file while it is open for reading.
        self._file = threading.RLock()
        self._require_known_version(version)

    def read(self) -> Content | None:
        """The content, or None while there is no file. Raises `DataFileError`."""
        try:
            with self._file:
                text = self._path.read_text(encoding="utf-8")
            return self._content.model_validate_json(text)
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as error:
            raise DataFileError(
                f"Nie można odczytać pliku danych {self._path}: {error}"
            ) from error

    def write(self, content: Content) -> None:
        """Replace the file. Raises `DataFileError`."""
        try:
            with self._file:
                write_json(self._path, content.model_dump(mode="json"))
        except OSError as error:
            raise DataFileError(
                f"Nie można zapisać pliku danych {self._path}: {error}"
            ) from error

    @contextmanager
    def changing(self) -> Iterator[None]:
        """Hold from reading to writing, so that no change made meanwhile is lost."""
        with self._file:
            yield

    def _require_known_version(self, version: int) -> None:
        # A file that is no JSON object states no version: reading it reports the
        # problem, and the rest of the application keeps working.
        try:
            stored = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(stored, dict) and stored.get("schema_version") != version:
            raise DataFileError(
                f"Plik danych {self._path} ma nieznaną schema_version "
                f"{stored.get('schema_version')!r} (obsługiwana: {version})."
            )

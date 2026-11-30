"""Keep a data file of the user: one JSON document with a `schema_version`.

A document is read and written as a whole, and every write replaces its file in
one step, so a file is either the previous version or the new one. A file of an
earlier version that is still supported is read as it is, and the next write
stores the current one. Messages about a file that cannot be read say what is
wrong without repeating its values, which can name people (the players of a game).
"""

import json
import threading
from collections.abc import Collection, Iterator
from contextlib import contextmanager
from pathlib import Path

from pydantic import BaseModel, ValidationError

from chess_analysis.json_files import write_json
from chess_analysis.repertoire.storage import DataFileError


class DataDocument[Content: BaseModel]:
    """The file at `path`, holding `content` in its schema version `version`.

    `content` also accepts the `earlier_versions`, and is written in `version`.
    Safe to share between threads. Raises `DataFileError` at once when the file
    states a version that is neither, because the application must not start on
    such data.
    """

    def __init__(
        self,
        path: Path,
        content: type[Content],
        *,
        version: int,
        earlier_versions: Collection[int] = (),
    ) -> None:
        self._path = path
        self._content = content
        # Windows cannot replace a file while it is open for reading.
        self._file = threading.RLock()
        self._require_known_version((*earlier_versions, version))

    def read(self) -> Content | None:
        """The content, or None while there is no file. Raises `DataFileError`."""
        try:
            with self._file:
                text = self._path.read_text(encoding="utf-8")
            return self._content.model_validate_json(text)
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as error:
            # Without the cause, whose text repeats the values.
            raise DataFileError(
                f"Nie można odczytać pliku danych {self._path}: {describe_problem(error)}"
            ) from None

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

    def _require_known_version(self, known: tuple[int, ...]) -> None:
        # A file that is no JSON object states no version: reading it reports the
        # problem, and the rest of the application keeps working.
        try:
            stored = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(stored, dict) and stored.get("schema_version") not in known:
            raise DataFileError(
                f"Plik danych {self._path} ma nieznaną schema_version "
                f"{stored.get('schema_version')!r} (obsługiwane: "
                f"{', '.join(map(str, known))})."
            )


def describe_problem(error: Exception) -> str:
    """What is wrong with data, without any of their values, which can name people."""
    if isinstance(error, UnicodeDecodeError):
        # Its message repeats a byte of the data.
        return "to nie jest tekst UTF-8"
    if not isinstance(error, ValidationError):
        return str(error)
    problems = error.errors(include_url=False, include_context=False, include_input=False)
    return ", ".join(
        f"{'.'.join(str(step) for step in problem['loc']) or '(całość)'}: {problem['type']}"
        for problem in problems
    )

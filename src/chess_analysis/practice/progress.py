"""Keep the practice progress of every variant in the data directory.

Every write replaces its file in one step, and a file that cannot be read is
never written over.
"""

import logging
import threading
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from chess_analysis.json_files import write_json
from chess_analysis.repertoire.storage import DataFileError

_PROGRESS_DIRECTORY = "practice"
_PROGRESS_SCHEMA_VERSION = 1

_log = logging.getLogger(__name__)


class VariantProgress(BaseModel):
    model_config = ConfigDict(frozen=True)

    # How many times the variant was practised to its target position.
    runs: int
    # The mistakes of the latest of these runs, and its date.
    last_mistakes: int
    last_date: date


class _ProgressFile(BaseModel):
    schema_version: Literal[_PROGRESS_SCHEMA_VERSION]
    # By variant id.
    variants: dict[str, VariantProgress]


class ProgressStore:
    """Safe to share between threads."""

    def __init__(self, data_dir: Path) -> None:
        self._data_dir = data_dir
        # Windows cannot replace a file while it is open for reading.
        self._files = threading.RLock()

    def load(self, opening_id: str) -> dict[str, VariantProgress]:
        """The progress by variant id; a file that cannot be read counts as none."""
        try:
            return self._read(opening_id)
        except DataFileError as error:
            _log.warning("%s", error)
            return {}

    def record_run(
        self, opening_id: str, variant_id: str, *, mistakes: int, day: date
    ) -> VariantProgress:
        """Add a finished run of the variant. Raises `DataFileError`."""
        path = self._path(opening_id)
        # Held from reading to writing, so that no run is lost.
        with self._files:
            variants = self._read(opening_id)
            previous = variants.get(variant_id)
            progress = VariantProgress(
                runs=1 if previous is None else previous.runs + 1,
                last_mistakes=mistakes,
                last_date=day,
            )
            variants[variant_id] = progress
            content = _ProgressFile(schema_version=_PROGRESS_SCHEMA_VERSION, variants=variants)
            try:
                write_json(path, content.model_dump(mode="json"))
            except OSError as error:
                raise DataFileError(
                    f"Nie można zapisać postępu w pliku {path}: {error}"
                ) from error
        return progress

    def _read(self, opening_id: str) -> dict[str, VariantProgress]:
        path = self._path(opening_id)
        try:
            with self._files:
                text = path.read_text(encoding="utf-8")
            return _ProgressFile.model_validate_json(text).variants
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as error:
            raise DataFileError(
                f"Nie można odczytać postępu z pliku {path}: {error}"
            ) from error

    def _path(self, opening_id: str) -> Path:
        return self._data_dir / _PROGRESS_DIRECTORY / f"{opening_id}.json"

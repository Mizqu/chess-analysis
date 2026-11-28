"""Keep Claude's explanations of variants in the data directory.

An explanation belongs to the main line that it was written about: once a rebuild
changes that line, the explanation is not shown. A file that cannot be used counts
as empty, and the next explanation replaces it.
"""

import logging
import threading
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from chess_analysis.json_files import write_json
from chess_analysis.repertoire.model import Repertoire, Variant

_DIRECTORY = "explanations"
_SCHEMA_VERSION = 1

_log = logging.getLogger(__name__)


class _Explanation(BaseModel):
    # The explained main line: its moves in UCI from the initial position.
    line: tuple[str, ...]
    text: str


class _ExplanationFile(BaseModel):
    schema_version: Literal[_SCHEMA_VERSION]
    # By variant id.
    variants: dict[str, _Explanation]


class ExplanationStore:
    """Safe to share between threads."""

    def __init__(self, data_dir: Path) -> None:
        self._directory = data_dir / _DIRECTORY
        # Windows cannot replace a file while it is open for reading.
        self._files = threading.RLock()

    def explanation(self, repertoire: Repertoire, variant: Variant) -> str | None:
        """The saved explanation of the variant's main line as it is now, if there is one."""
        return _current(self._saved(repertoire.opening_id), repertoire, variant)

    def explained(self, repertoire: Repertoire) -> Repertoire:
        """`repertoire` with every variant carrying the explanation of its main line."""
        saved = self._saved(repertoire.opening_id)
        variants = tuple(
            variant.model_copy(update={"explanation": _current(saved, repertoire, variant)})
            for variant in repertoire.variants
        )
        return repertoire.model_copy(update={"variants": variants})

    def save(self, repertoire: Repertoire, variant: Variant, text: str) -> None:
        """Save `text` as the explanation of the variant's main line. Raises `OSError`."""
        path = self._path(repertoire.opening_id)
        # Held from reading to writing, so that no explanation is lost.
        with self._files:
            variants = self._read(path)
            variants[variant.id] = _Explanation(line=_line(repertoire, variant), text=text)
            content = _ExplanationFile(schema_version=_SCHEMA_VERSION, variants=variants)
            write_json(path, content.model_dump(mode="json"))

    def _saved(self, opening_id: str) -> dict[str, _Explanation]:
        path = self._path(opening_id)
        # Showing and exporting a repertoire do not depend on its explanations.
        try:
            return self._read(path)
        except OSError as error:
            _log.warning("Pominięto nieczytelne wyjaśnienia %s: %s", path, error)
            return {}

    def _read(self, path: Path) -> dict[str, _Explanation]:
        try:
            with self._files:
                content = path.read_text(encoding="utf-8")
            return _ExplanationFile.model_validate_json(content).variants
        except FileNotFoundError:
            return {}
        except ValueError as error:
            _log.warning("Pominięto błędny plik wyjaśnień %s: %s", path, error)
            return {}

    def _path(self, opening_id: str) -> Path:
        return self._directory / f"{opening_id}.json"


def _current(
    saved: dict[str, _Explanation], repertoire: Repertoire, variant: Variant
) -> str | None:
    found = saved.get(variant.id)
    if found is None or found.line != _line(repertoire, variant):
        return None
    return found.text


def _line(repertoire: Repertoire, variant: Variant) -> tuple[str, ...]:
    return tuple(move.uci for move in (*repertoire.opening_moves, *variant.moves))

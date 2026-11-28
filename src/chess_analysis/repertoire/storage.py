"""Keep the built repertoires and the user's own moves in the data directory.

Every write replaces its file in one step, so a file is either the previous
version or the new one.
"""

import json
import logging
import threading
from pathlib import Path
from typing import Literal

import chess
from pydantic import BaseModel

from chess_analysis.config import Opening
from chess_analysis.json_files import write_json
from chess_analysis.repertoire.model import Repertoire

_REPERTOIRE_DIRECTORY = "repertoires"
_CHOICE_DIRECTORY = "choices"
_REPERTOIRE_SCHEMA_VERSION = 1
_CHOICE_SCHEMA_VERSION = 1

_log = logging.getLogger(__name__)


class DataFileError(Exception):
    """A file with the user's data cannot be used; the message is written for the user."""


class _RepertoireFile(BaseModel):
    schema_version: Literal[_REPERTOIRE_SCHEMA_VERSION]
    repertoire: Repertoire


class _ChoiceFile(BaseModel):
    schema_version: Literal[_CHOICE_SCHEMA_VERSION]
    # A position (the first four FEN fields) and the user's move in it, in UCI.
    choices: dict[str, str]


class RepertoireStore:
    """Safe to share between threads."""

    def __init__(self, data_dir: Path) -> None:
        self._data_dir = data_dir
        # Windows cannot replace a file while it is open for reading.
        self._files = threading.RLock()

    def load(self, opening: Opening) -> Repertoire | None:
        """The repertoire built for the opening as it is configured now, if there is one.

        A file that cannot be used counts as none: building replaces it.
        """
        path = self._path(_REPERTOIRE_DIRECTORY, opening.id)
        try:
            repertoire = _RepertoireFile.model_validate_json(self._read(path)).repertoire
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as error:
            _log.warning("Pominięto nieczytelny repertuar %s: %s", path, error)
            return None
        built_for = [move.uci for move in repertoire.opening_moves], repertoire.color
        moves = [move.uci() for move in opening.position().move_stack]
        if built_for != (moves, opening.color):
            return None
        return repertoire

    def save(self, repertoire: Repertoire) -> None:
        content = _RepertoireFile(
            schema_version=_REPERTOIRE_SCHEMA_VERSION, repertoire=repertoire
        )
        with self._files:
            write_json(
                self._path(_REPERTOIRE_DIRECTORY, repertoire.opening_id),
                content.model_dump(mode="json"),
            )

    def choices(self, opening_id: str) -> dict[str, str]:
        """The user's moves by position. Raises `DataFileError`."""
        path = self._path(_CHOICE_DIRECTORY, opening_id)
        try:
            choices = _ChoiceFile.model_validate(json.loads(self._read(path))).choices
            for position, uci in choices.items():
                chess.Board(f"{position} 0 1").parse_uci(uci)
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as error:
            raise DataFileError(f"Nie można odczytać wyborów z pliku {path}: {error}") from error
        return choices

    def set_choice(self, opening_id: str, board: chess.Board, move: chess.Move | None) -> None:
        """Save the user's legal `move` for the position, or remove it when None.

        Raises `DataFileError`.
        """
        path = self._path(_CHOICE_DIRECTORY, opening_id)
        # Held from reading to writing, so that no change is lost.
        with self._files:
            choices = self.choices(opening_id)
            if move is None:
                choices.pop(board.epd(), None)
            else:
                choices[board.epd()] = move.uci()
            content = _ChoiceFile(schema_version=_CHOICE_SCHEMA_VERSION, choices=choices)
            try:
                write_json(path, content.model_dump(mode="json"))
            except OSError as error:
                raise DataFileError(
                    f"Nie można zapisać wyborów w pliku {path}: {error}"
                ) from error

    def _path(self, directory: str, opening_id: str) -> Path:
        return self._data_dir / directory / f"{opening_id}.json"

    def _read(self, path: Path) -> str:
        with self._files:
            return path.read_text(encoding="utf-8")

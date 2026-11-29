"""Keep the built repertoires and the user's own moves in the data directory.

Every write replaces its file in one step, so a file is either the previous
version or the new one.
"""

import json
import logging
import threading
from pathlib import Path
from typing import Annotated, Literal

import chess
from pydantic import BaseModel, ConfigDict, Field, PositiveInt, TypeAdapter

from chess_analysis.config import Opening
from chess_analysis.json_files import write_json
from chess_analysis.repertoire.model import Repertoire

_REPERTOIRE_DIRECTORY = "repertoires"
_CHOICE_DIRECTORY = "choices"
_REPERTOIRE_SCHEMA_VERSION = 3
# Version 2 marks no variant as added by the user's own games.
_UNMARKED_REPERTOIRE_SCHEMA_VERSION = 2
# Version 1 holds no assessments of the saved choices either.
_UNASSESSED_REPERTOIRE_SCHEMA_VERSION = 1
_CHOICE_SCHEMA_VERSION = 2
# Version 1 holds the moves without the move numbers of their positions.
_UNNUMBERED_CHOICE_SCHEMA_VERSION = 1

_log = logging.getLogger(__name__)


class DataFileError(Exception):
    """A file with the user's data cannot be used; the message is written for the user."""


class Choice(BaseModel):
    """The user's own move in a position."""

    model_config = ConfigDict(frozen=True)

    # In UCI.
    move: str
    # Of the position as it was reached when the choice was saved; unknown for a
    # choice saved before the numbers were kept.
    move_number: PositiveInt | None


class _RepertoireFile(BaseModel):
    schema_version: Literal[
        _UNASSESSED_REPERTOIRE_SCHEMA_VERSION,
        _UNMARKED_REPERTOIRE_SCHEMA_VERSION,
        _REPERTOIRE_SCHEMA_VERSION,
    ]
    repertoire: Repertoire


class _ChoiceFile(BaseModel):
    schema_version: Literal[_CHOICE_SCHEMA_VERSION]
    # By position: the first four FEN fields.
    choices: dict[str, Choice]


class _UnnumberedChoiceFile(BaseModel):
    schema_version: Literal[_UNNUMBERED_CHOICE_SCHEMA_VERSION]
    # A position and the user's move in it, in UCI.
    choices: dict[str, str]


_ANY_CHOICE_FILE = TypeAdapter(
    Annotated[_ChoiceFile | _UnnumberedChoiceFile, Field(discriminator="schema_version")]
)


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

    def choices(self, opening_id: str) -> dict[str, Choice]:
        """The user's moves by position. Raises `DataFileError`."""
        path = self._path(_CHOICE_DIRECTORY, opening_id)
        try:
            choices = _parse_choices(self._read(path))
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
                choices[board.epd()] = Choice(
                    move=move.uci(), move_number=board.fullmove_number
                )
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


def _parse_choices(content: str) -> dict[str, Choice]:
    """The choices in a file of either version, or `ValueError`."""
    stored = _ANY_CHOICE_FILE.validate_python(json.loads(content))
    if isinstance(stored, _UnnumberedChoiceFile):
        choices = {
            position: Choice(move=uci, move_number=None)
            for position, uci in stored.choices.items()
        }
    else:
        choices = stored.choices
    for position, choice in choices.items():
        board = chess.Board(f"{position} 0 1")
        # The engine, which judges every choice, can crash on an impossible position.
        if not board.is_valid():
            raise ValueError(f"niemożliwa pozycja: {position}")
        board.parse_uci(choice.move)
    return choices

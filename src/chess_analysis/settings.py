"""Remember the engine settings that the user chose last (games specification 4.7)."""

from pathlib import Path
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, TypeAdapter

from chess_analysis.config import AnalysisDepth, AnalysisLineCount
from chess_analysis.data_documents import DataDocument

# The depth that stands for "no limit".
UNLIMITED_DEPTH = 0


def _unlimited_or_allowed(depth: int) -> int:
    if depth != UNLIMITED_DEPTH:
        TypeAdapter(AnalysisDepth).validate_python(depth)
    return depth


# A depth that the user can choose: no limit, or one that an analysis accepts.
ChosenDepth = Annotated[int, AfterValidator(_unlimited_or_allowed)]

_SETTINGS_FILE = "settings.json"
_SETTINGS_SCHEMA_VERSION = 1


class EngineSettings(BaseModel):
    """How the user wants positions analysed."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    lines: AnalysisLineCount
    depth: ChosenDepth


class _SettingsFile(BaseModel):
    schema_version: Literal[_SETTINGS_SCHEMA_VERSION]
    engine: EngineSettings


class SettingsStore:
    """Safe to share between threads.

    `first` applies until the user chooses. Raises `DataFileError` when the stored
    file has an unknown schema version.
    """

    def __init__(self, data_dir: Path, first: EngineSettings) -> None:
        self._first = first
        self._document = DataDocument(
            data_dir / _SETTINGS_FILE, _SettingsFile, version=_SETTINGS_SCHEMA_VERSION
        )

    def engine(self) -> EngineSettings:
        """The latest choice. Raises `DataFileError`."""
        stored = self._document.read()
        return self._first if stored is None else stored.engine

    def set_engine(self, settings: EngineSettings) -> None:
        """Keep `settings` instead of any earlier choice. Raises `DataFileError`."""
        self._document.write(
            _SettingsFile(schema_version=_SETTINGS_SCHEMA_VERSION, engine=settings)
        )

"""Remember the settings that the user chose last.

They say how positions are analysed (games specification 4.7), in which range
the games are searched for a position (position games specification 4.3) and whether
the analyses of the history are made again (game accuracy specification 4.3).
"""

import logging
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, TypeAdapter

from chess_analysis.config import (
    AnalysisDepth,
    AnalysisLineCount,
    SearchDays,
    SearchMaxMove,
)
from chess_analysis.data_documents import DataDocument
from chess_analysis.repertoire.storage import DataFileError

# The depth that stands for "no limit".
UNLIMITED_DEPTH = 0


def _unlimited_or_allowed(depth: int) -> int:
    if depth != UNLIMITED_DEPTH:
        TypeAdapter(AnalysisDepth).validate_python(depth)
    return depth


# A depth that the user can choose: no limit, or one that an analysis accepts.
ChosenDepth = Annotated[int, AfterValidator(_unlimited_or_allowed)]

_SETTINGS_FILE = "settings.json"
_SETTINGS_SCHEMA_VERSION = 3
# Version 1 holds the engine settings alone, version 2 adds the position search.
_ENGINE_ONLY_SETTINGS_SCHEMA_VERSION = 1
_WITHOUT_HISTORY_SETTINGS_SCHEMA_VERSION = 2

_log = logging.getLogger(__name__)


class EngineSettings(BaseModel):
    """How the user wants positions analysed."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    lines: AnalysisLineCount
    depth: ChosenDepth


class PositionSearchSettings(BaseModel):
    """In which range the user wants the games searched for a position."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    # Games that ended at most so many days back.
    days: SearchDays
    # Positions up to Black's move of this number.
    max_move: SearchMaxMove


class HistoryReanalysisSettings(BaseModel):
    """Whether the games whose analysis is of earlier rules or shallower are analysed again."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    enabled: bool


class _SettingsFile(BaseModel):
    schema_version: Literal[
        _ENGINE_ONLY_SETTINGS_SCHEMA_VERSION,
        _WITHOUT_HISTORY_SETTINGS_SCHEMA_VERSION,
        _SETTINGS_SCHEMA_VERSION,
    ]
    # Each is absent until the user chooses it.
    engine: EngineSettings | None = None
    position_search: PositionSearchSettings | None = None
    history_reanalysis: HistoryReanalysisSettings | None = None


class SettingsStore:
    """Safe to share between threads.

    `engine`, `position_search` and `history_reanalysis` apply until the user
    chooses. Raises `DataFileError` when the stored file has an unknown schema version.
    """

    def __init__(
        self,
        data_dir: Path,
        *,
        engine: EngineSettings,
        position_search: PositionSearchSettings,
        history_reanalysis: HistoryReanalysisSettings,
    ) -> None:
        self._first_engine = engine
        self._first_position_search = position_search
        self._first_history_reanalysis = history_reanalysis
        self._document = DataDocument(
            data_dir / _SETTINGS_FILE,
            _SettingsFile,
            version=_SETTINGS_SCHEMA_VERSION,
            earlier_versions=(
                _ENGINE_ONLY_SETTINGS_SCHEMA_VERSION,
                _WITHOUT_HISTORY_SETTINGS_SCHEMA_VERSION,
            ),
        )

    def engine(self) -> EngineSettings:
        """The latest choice. Raises `DataFileError`."""
        stored = self._document.read()
        if stored is None or stored.engine is None:
            return self._first_engine
        return stored.engine

    def set_engine(self, settings: EngineSettings) -> None:
        """Keep `settings` instead of any earlier choice. Raises `DataFileError`."""
        self._keep(engine=settings)

    def position_search(self) -> PositionSearchSettings:
        """The latest choice. Raises `DataFileError`."""
        stored = self._document.read()
        if stored is None or stored.position_search is None:
            return self._first_position_search
        return stored.position_search

    def set_position_search(self, settings: PositionSearchSettings) -> None:
        """Keep `settings` instead of any earlier choice. Raises `DataFileError`."""
        self._keep(position_search=settings)

    def history_reanalysis(self) -> HistoryReanalysisSettings:
        """The latest choice. Raises `DataFileError`."""
        stored = self._document.read()
        if stored is None or stored.history_reanalysis is None:
            return self._first_history_reanalysis
        return stored.history_reanalysis

    def set_history_reanalysis(self, settings: HistoryReanalysisSettings) -> None:
        """Keep `settings` instead of any earlier choice. Raises `DataFileError`."""
        self._keep(history_reanalysis=settings)

    def _keep(self, **chosen: BaseModel) -> None:
        """Write the chosen part of the file beside what it already holds.

        A file that cannot be read is replaced, so the rest of it is lost.
        Raises `DataFileError`.
        """
        with self._document.changing():
            try:
                stored = self._document.read()
            except DataFileError as error:
                _log.warning("Zastępuję nieczytelny plik ustawień. %s", error)
                stored = None
            if stored is None:
                stored = _SettingsFile(schema_version=_SETTINGS_SCHEMA_VERSION)
            self._document.write(
                stored.model_copy(
                    update={"schema_version": _SETTINGS_SCHEMA_VERSION, **chosen}
                )
            )

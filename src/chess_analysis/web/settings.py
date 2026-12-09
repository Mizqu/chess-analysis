"""Routes of the settings that the user chose last: of the engine, the position search
and the recalculation of the history of games.
"""

from collections.abc import Callable

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict

from chess_analysis.repertoire.storage import DataFileError
from chess_analysis.settings import (
    EngineSettings,
    HistoryReanalysisSettings,
    PositionSearchSettings,
    SettingsStore,
)


class HistoryReanalysisState(BaseModel):
    """The choice, and how many games wait for their recalculation, paused or not."""

    model_config = ConfigDict(frozen=True)

    enabled: bool
    waiting: int


def settings_router(
    store: SettingsStore,
    *,
    on_search_days_change: Callable[[], None],
    history_waiting: Callable[[], int],
    on_history_reanalysis_enabled: Callable[[], None],
) -> APIRouter:
    """`on_search_days_change` is called once other days of the position search are kept.

    `history_waiting` counts the games that wait for a recalculation, and
    `on_history_reanalysis_enabled` is called once the recalculation is kept as on.
    """
    router = APIRouter(prefix="/api/settings")

    @router.get("/engine")
    def show_engine_settings() -> EngineSettings:
        try:
            return store.engine()
        except DataFileError as error:
            raise HTTPException(500, detail=str(error)) from error

    @router.put("/engine")
    def change_engine_settings(settings: EngineSettings) -> EngineSettings:
        try:
            store.set_engine(settings)
        except DataFileError as error:
            raise HTTPException(500, detail=str(error)) from error
        return settings

    @router.get("/position-search")
    def show_position_search_settings() -> PositionSearchSettings:
        try:
            return store.position_search()
        except DataFileError as error:
            raise HTTPException(500, detail=str(error)) from error

    @router.put("/position-search")
    def change_position_search_settings(
        settings: PositionSearchSettings,
    ) -> PositionSearchSettings:
        try:
            previous = store.position_search().days
        except DataFileError:
            # The unreadable file is replaced now, so the days may be other ones.
            previous = None
        try:
            store.set_position_search(settings)
        except DataFileError as error:
            raise HTTPException(500, detail=str(error)) from error
        if settings.days != previous:
            on_search_days_change()
        return settings

    def history_state(enabled: bool) -> HistoryReanalysisState:
        return HistoryReanalysisState(enabled=enabled, waiting=history_waiting())

    @router.get("/history-reanalysis")
    def show_history_reanalysis() -> HistoryReanalysisState:
        try:
            return history_state(store.history_reanalysis().enabled)
        except DataFileError as error:
            raise HTTPException(500, detail=str(error)) from error

    @router.put("/history-reanalysis")
    def change_history_reanalysis(
        settings: HistoryReanalysisSettings,
    ) -> HistoryReanalysisState:
        try:
            store.set_history_reanalysis(settings)
        except DataFileError as error:
            raise HTTPException(500, detail=str(error)) from error
        if settings.enabled:
            on_history_reanalysis_enabled()
        return history_state(settings.enabled)

    return router

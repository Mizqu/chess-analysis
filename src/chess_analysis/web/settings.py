"""Routes of the settings that the user chose last: of the engine and the position search."""

from collections.abc import Callable

from fastapi import APIRouter, HTTPException

from chess_analysis.repertoire.storage import DataFileError
from chess_analysis.settings import EngineSettings, PositionSearchSettings, SettingsStore


def settings_router(
    store: SettingsStore, *, on_search_days_change: Callable[[], None]
) -> APIRouter:
    """`on_search_days_change` is called once other days of the position search are kept."""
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

    return router

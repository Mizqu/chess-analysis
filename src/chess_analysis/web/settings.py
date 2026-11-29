"""Routes of the engine settings that the user chose last."""

from fastapi import APIRouter, HTTPException

from chess_analysis.repertoire.storage import DataFileError
from chess_analysis.settings import EngineSettings, SettingsStore


def settings_router(store: SettingsStore) -> APIRouter:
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

    return router

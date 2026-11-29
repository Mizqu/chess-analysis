"""Routes of the collection of games: the list, one game and the synchronisation."""

import asyncio
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StrictInt

from chess_analysis.chess_com import ChessComError, ChessComRateLimited, Month
from chess_analysis.config import Opening
from chess_analysis.game_collection.events import GameFeed, Subscription
from chess_analysis.game_collection.games import (
    NO_OPENING,
    Color,
    Game,
    GameFilter,
    GameSummary,
    TimeClass,
    UserResult,
)
from chess_analysis.game_collection.storage import GameStore
from chess_analysis.game_collection.synchronization import (
    MonthImport,
    Synchronization,
    SyncStatus,
)
from chess_analysis.repertoire.storage import DataFileError
from chess_analysis.web.server_sent_events import EventStream

# How often a stream of events looks for news.
_POLL_SECONDS = 0.2


class GameList(BaseModel):
    # Newest first.
    games: list[GameSummary]
    sync: SyncStatus


class MonthRequest(BaseModel):
    year: Annotated[StrictInt, Field(ge=1, le=9999)]
    month: Annotated[StrictInt, Field(ge=1, le=12)]


def games_router(
    openings: list[Opening],
    store: GameStore,
    synchronization: Synchronization,
    feed: GameFeed,
) -> APIRouter:
    router = APIRouter(prefix="/api/games")
    opening_filters = {opening.id for opening in openings} | {NO_OPENING}

    @router.get("")
    def list_games(
        time_class: TimeClass | None = None,
        color: Color | None = None,
        result: UserResult | None = None,
        opening_id: str | None = None,
    ) -> GameList:
        if opening_id is not None and opening_id not in opening_filters:
            raise HTTPException(422, detail=f"Nieznany debiut {opening_id!r}.")
        wanted = GameFilter(
            time_class=time_class, color=color, result=result, opening_id=opening_id
        )
        return GameList(
            games=[game.summary() for game in store.games() if wanted.allows(game)],
            sync=synchronization.status(),
        )

    @router.get("/events")
    async def follow_games() -> EventStream:
        """Server-sent events: `sync_status` at once, then what happens to the collection."""
        subscription = feed.subscribe()
        return EventStream(
            _events(subscription, synchronization.status()), on_close=subscription.close
        )

    @router.post("/sync", status_code=202)
    def check_now() -> SyncStatus:
        synchronization.request_check()
        return synchronization.status()

    @router.post("/months")
    def fetch_month(request: MonthRequest) -> MonthImport:
        try:
            return synchronization.fetch_month(Month(request.year, request.month))
        except ChessComRateLimited as error:
            raise HTTPException(429, detail=str(error)) from error
        except ChessComError as error:
            raise HTTPException(502, detail=str(error)) from error
        except DataFileError as error:
            raise HTTPException(500, detail=str(error)) from error

    @router.get("/{uuid}")
    def show_game(uuid: str) -> Game:
        game = store.game(uuid)
        if game is None:
            raise HTTPException(404, detail="Nie ma takiej partii w zbiorze.")
        return game

    return router


async def _events(
    subscription: Subscription, status: SyncStatus
) -> AsyncIterator[tuple[str, dict]]:
    yield "sync_status", status.model_dump(mode="json")
    while True:
        for event in subscription.take():
            yield event
        await asyncio.sleep(_POLL_SECONDS)

"""Routes that describe the configured openings."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from chess_analysis.config import Opening
from chess_analysis.web.notation import PlayedMove, played_moves


class OpeningSummary(BaseModel):
    id: str
    name: str
    color: Literal["white", "black"]
    moves: list[PlayedMove]
    fen: str


class OpeningList(BaseModel):
    openings: list[OpeningSummary]


def _summarize(opening: Opening) -> OpeningSummary:
    position = opening.position()
    return OpeningSummary(
        id=opening.id,
        name=opening.name,
        color=opening.color,
        moves=played_moves(position.root(), position.move_stack),
        fen=position.fen(),
    )


def openings_router(openings: list[Opening]) -> APIRouter:
    router = APIRouter(prefix="/api/openings")
    listing = OpeningList(openings=[_summarize(opening) for opening in openings])

    @router.get("")
    def list_openings() -> OpeningList:
        return listing

    return router

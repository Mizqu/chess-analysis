"""Routes that describe the configured openings."""

from typing import Literal

import chess
from fastapi import APIRouter
from pydantic import BaseModel

from chess_analysis.config import Opening


class PlayedMove(BaseModel):
    uci: str
    san: str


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
    replay = chess.Board()
    moves = []
    for move in position.move_stack:
        moves.append(PlayedMove(uci=move.uci(), san=replay.san(move)))
        replay.push(move)
    return OpeningSummary(
        id=opening.id,
        name=opening.name,
        color=opening.color,
        moves=moves,
        fen=position.fen(),
    )


def openings_router(openings: list[Opening]) -> APIRouter:
    router = APIRouter(prefix="/api/openings")
    listing = OpeningList(openings=[_summarize(opening) for opening in openings])

    @router.get("")
    def list_openings() -> OpeningList:
        return listing

    return router

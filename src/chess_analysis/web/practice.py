"""Routes that start a practice session and take the user's moves."""

from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from chess_analysis.config import Opening
from chess_analysis.practice.sessions import (
    IllegalMove,
    PracticeError,
    PracticeSessions,
    SessionOver,
    SessionState,
    UnknownSession,
    UnknownVariant,
)
from chess_analysis.repertoire.storage import RepertoireStore
from chess_analysis.web.openings import built_repertoire, find_opening

_STATUSES: dict[type[PracticeError], int] = {
    UnknownVariant: 404,
    UnknownSession: 404,
    SessionOver: 409,
    IllegalMove: 422,
}


class SessionRequest(BaseModel):
    opening_id: str
    # Null draws a variant, each as likely as its share.
    variant_id: str | None = None


class MoveRequest(BaseModel):
    # In UCI.
    move: str


def practice_router(
    openings: list[Opening], store: RepertoireStore, sessions: PracticeSessions
) -> APIRouter:
    router = APIRouter(prefix="/api/practice/sessions")

    @router.post("", status_code=201)
    def start_session(request: SessionRequest) -> SessionState:
        opening = find_opening(openings, request.opening_id)
        repertoire = built_repertoire(store, opening)
        with _refusals():
            return sessions.start(opening, repertoire, request.variant_id)

    @router.post("/{session_id}/moves")
    def play_move(session_id: str, request: MoveRequest) -> SessionState:
        with _refusals():
            return sessions.play(session_id, request.move)

    return router


@contextmanager
def _refusals() -> Iterator[None]:
    """Answer with the reason why practising cannot go on."""
    try:
        yield
    except PracticeError as error:
        raise HTTPException(_STATUSES[type(error)], detail=str(error)) from error

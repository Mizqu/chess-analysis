"""Routes that build repertoires, report the progress and change the user's own moves."""

import asyncio
import json
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager

import chess
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, StrictBool

from chess_analysis.config import Opening
from chess_analysis.repertoire.build_jobs import BuildInProgress, BuildJobs, BuildState
from chess_analysis.repertoire.storage import DataFileError, RepertoireStore
from chess_analysis.web.notation import parse_position
from chess_analysis.web.openings import find_opening

# How often a stream of events looks for news.
_POLL_SECONDS = 0.2


class BuildRequest(BaseModel):
    # Ask the explorer again for positions it has cached.
    refresh: StrictBool


class ChoiceRequest(BaseModel):
    fen: str
    # In UCI; null removes the choice, so that the recommended move is played again.
    move: str | None


def builds_router(openings: list[Opening], store: RepertoireStore, builds: BuildJobs) -> APIRouter:
    router = APIRouter(prefix="/api/openings/{opening_id}")

    @router.post("/build", status_code=202)
    def start_build(opening_id: str, request: BuildRequest) -> BuildState:
        opening = find_opening(openings, opening_id)
        with _refusals():
            return builds.start(opening, refresh=request.refresh)

    @router.get("/build/events")
    async def follow_build(opening_id: str) -> StreamingResponse:
        """Server-sent events `progress`, then `done` or `error`."""
        find_opening(openings, opening_id)
        if builds.state(opening_id) is None:
            raise HTTPException(404, detail="Ten debiut nie był budowany od startu aplikacji.")
        return StreamingResponse(
            _events(builds, opening_id),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache"},
        )

    @router.put("/choices", status_code=202)
    def change_choice(opening_id: str, request: ChoiceRequest) -> BuildState:
        """Save or remove the user's own move and build the repertoire again."""
        opening = find_opening(openings, opening_id)
        board = parse_position(request.fen)
        if board.turn != (chess.WHITE if opening.color == "white" else chess.BLACK):
            raise HTTPException(422, detail="W tej pozycji nie rusza użytkownik.")
        move = None if request.move is None else _legal_move(board, request.move)
        with _refusals():
            return builds.start(
                opening,
                refresh=False,
                prepare=lambda: store.set_choice(opening.id, board, move),
            )

    return router


def _legal_move(board: chess.Board, uci: str) -> chess.Move:
    try:
        move = board.parse_uci(uci)
    except ValueError:
        move = chess.Move.null()
    # The null move "0000" parses on any board.
    if not move:
        raise HTTPException(422, detail=f"Nielegalny ruch: {uci!r}.")
    return move


@contextmanager
def _refusals() -> Iterator[None]:
    """Answer with the reason why a build did not start."""
    try:
        yield
    except BuildInProgress as error:
        raise HTTPException(409, detail=str(error)) from error
    except DataFileError as error:
        raise HTTPException(500, detail=str(error)) from error


async def _events(builds: BuildJobs, opening_id: str) -> AsyncIterator[str]:
    sent = None
    while True:
        state = builds.state(opening_id)
        if state != sent:
            sent = state
            if state.status == "running":
                yield _event("progress", state.progress.model_dump(mode="json"))
            elif state.status == "done":
                yield _event("done", {})
                return
            else:
                yield _event("error", {"message": state.error})
                return
        await asyncio.sleep(_POLL_SECONDS)


def _event(name: str, data: dict) -> str:
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

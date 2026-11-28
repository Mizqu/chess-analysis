"""Routes of the conversation with Claude."""

import dataclasses
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, StringConstraints

from chess_analysis.assistant import (
    Answer,
    AnswerCompleted,
    AnswerEvent,
    AnswerFailed,
    AnswerText,
    Assistant,
    ShownLine,
    StudyContext,
)
from chess_analysis.config import Opening
from chess_analysis.web.notation import parse_position
from chess_analysis.web.server_sent_events import EventStream

_EVENT_NAMES: dict[type[AnswerEvent], str] = {
    AnswerText: "text",
    ShownLine: "board",
    AnswerFailed: "error",
    AnswerCompleted: "done",
}


class ChatRequest(BaseModel):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    # The displayed position.
    fen: str
    # Both are null when the position is not looked at as a part of a repertoire.
    opening_id: str | None = None
    variant_id: str | None = None


def chat_router(assistant: Assistant, openings: list[Opening]) -> APIRouter:
    router = APIRouter(prefix="/api/chat")
    by_id = {opening.id: opening for opening in openings}

    @router.post("")
    async def ask(request: ChatRequest) -> EventStream:
        board = parse_position(request.fen)
        opening = None
        if request.opening_id is not None:
            opening = by_id.get(request.opening_id)
            if opening is None:
                raise HTTPException(422, detail=f"Nieznany debiut {request.opening_id!r}.")
        answer = assistant.ask(
            request.message, StudyContext(board, opening, request.variant_id)
        )
        # A reader who leaves also stops Claude.
        return EventStream(_named_events(answer), on_close=answer.abandon)

    @router.delete("", status_code=204)
    async def start_a_new_conversation() -> None:
        await assistant.new_conversation()

    return router


async def _named_events(answer: Answer) -> AsyncIterator[tuple[str, dict]]:
    async for event in answer.events():
        yield _EVENT_NAMES[type(event)], dataclasses.asdict(event)

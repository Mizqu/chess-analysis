"""Routes of the conversation with Claude."""

from typing import Annotated

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, StringConstraints

from chess_analysis.assistant import Assistant, StudyContext
from chess_analysis.config import Opening
from chess_analysis.repertoire.model import Variant
from chess_analysis.repertoire.storage import RepertoireStore
from chess_analysis.web.answer_events import named_events
from chess_analysis.web.notation import parse_position
from chess_analysis.web.server_sent_events import EventStream


class ChatRequest(BaseModel):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    # The displayed position.
    fen: str
    # Both are null when the position is not looked at as a part of a repertoire.
    opening_id: str | None = None
    variant_id: str | None = None


def chat_router(
    assistant: Assistant, openings: list[Opening], repertoires: RepertoireStore
) -> APIRouter:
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
        variant = None
        if request.variant_id is not None:
            variant = _variant(repertoires, opening, request.variant_id)
        answer = assistant.ask(request.message, StudyContext(board, opening, variant))
        # A reader who leaves also stops Claude.
        return EventStream(named_events(answer), on_close=answer.abandon)

    @router.delete("", status_code=204)
    async def start_a_new_conversation() -> None:
        await assistant.new_conversation()

    return router


def _variant(
    repertoires: RepertoireStore, opening: Opening | None, variant_id: str
) -> Variant:
    """The variant of the opening's repertoire; an unknown one is answered with 422."""
    repertoire = None if opening is None else repertoires.load(opening)
    variant = None if repertoire is None else repertoire.find_variant(variant_id)
    if variant is None:
        raise HTTPException(
            422, detail=f"Nie ma wariantu {variant_id!r} w repertuarze debiutu."
        )
    return variant

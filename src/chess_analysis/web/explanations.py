"""The route that explains the plan of a variant with Claude and keeps the explanation."""

import asyncio
import functools
from collections.abc import AsyncIterator, Callable

import chess
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, StrictBool

from chess_analysis.assistant import (
    EXPLANATION_REQUEST,
    Answer,
    AnswerCompleted,
    AnswerFailed,
    AnswerText,
    Assistant,
    StudyContext,
)
from chess_analysis.config import Opening
from chess_analysis.repertoire.explanations import ExplanationStore
from chess_analysis.repertoire.storage import RepertoireStore
from chess_analysis.web.answer_events import named_event
from chess_analysis.web.openings import built_repertoire, find_opening
from chess_analysis.web.server_sent_events import EventStream


class ExplanationRequest(BaseModel):
    # Ask Claude again even when an explanation is saved.
    regenerate: StrictBool


def explanations_router(
    openings: list[Opening],
    repertoires: RepertoireStore,
    explanations: ExplanationStore,
    explainer: Assistant,
) -> APIRouter:
    """`explainer` answers each request in a conversation of its own."""
    router = APIRouter(prefix="/api/openings/{opening_id}/variants/{variant_id}")

    @router.post("/explanation")
    async def explain(
        opening_id: str, variant_id: str, request: ExplanationRequest
    ) -> EventStream:
        """Answers with the events of the chat."""
        opening = find_opening(openings, opening_id)
        repertoire = built_repertoire(repertoires, opening)
        variant = repertoire.find_variant(variant_id)
        if variant is None:
            raise HTTPException(404, detail="Nie ma takiego wariantu w repertuarze.")
        if not request.regenerate:
            saved = explanations.explanation(repertoire, variant)
            if saved is not None:
                return EventStream(_saved_events(saved))
        target = variant.moves[-1].fen if variant.moves else repertoire.start_fen
        answer = explainer.ask(
            EXPLANATION_REQUEST, StudyContext(chess.Board(target), opening, variant)
        )
        save = functools.partial(explanations.save, repertoire, variant)
        return EventStream(_events_saving(answer, save), on_close=answer.abandon)

    return router


async def _saved_events(text: str) -> AsyncIterator[tuple[str, dict]]:
    yield named_event(AnswerText(text))
    yield named_event(AnswerCompleted())


async def _events_saving(
    answer: Answer, save: Callable[[str], None]
) -> AsyncIterator[tuple[str, dict]]:
    """The events of `answer`. Only a complete one is saved, before its end is reported."""
    pieces = []
    async for event in answer.events():
        if isinstance(event, AnswerText):
            pieces.append(event.text)
        elif isinstance(event, AnswerCompleted):
            failure = await _save("".join(pieces).strip(), save)
            if failure is not None:
                event = failure
        yield named_event(event)


async def _save(text: str, save: Callable[[str], None]) -> AnswerFailed | None:
    """Why `text` was not saved, or None when it was."""
    if not text:
        return AnswerFailed("failed", "Claude nie napisał wyjaśnienia. Spróbuj ponownie.")
    try:
        # In a thread: writing waits for the disk.
        await asyncio.to_thread(save, text)
    except OSError as error:
        return AnswerFailed("not_saved", f"Nie można zapisać wyjaśnienia: {error}")
    return None

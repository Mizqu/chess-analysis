"""Routes of the opening catalog: its variants, and their descriptions by Claude and the user."""

from collections.abc import AsyncIterator
from typing import Annotated

import chess
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, StrictBool, StringConstraints

from chess_analysis.assistant import (
    CATALOG_DESCRIPTION_REQUEST,
    Answer,
    AnswerCompleted,
    AnswerFailed,
    Assistant,
    StudyContext,
)
from chess_analysis.catalog.descriptions import (
    DescriptionContent,
    DescriptionRejected,
    DescriptionStore,
    DescriptionView,
    PieceKind,
    view,
)
from chess_analysis.catalog.overview import Catalog, catalog_of
from chess_analysis.catalog.position import catalog_position
from chess_analysis.catalog.recording import DescriptionRecording
from chess_analysis.config import CatalogConfig, Opening
from chess_analysis.game_collection.storage import GameStore
from chess_analysis.repertoire.model import Variant
from chess_analysis.repertoire.storage import DataFileError, RepertoireStore
from chess_analysis.web.answer_events import named_event
from chess_analysis.web.openings import built_repertoire, find_opening
from chess_analysis.web.server_sent_events import EventStream

_Text = Annotated[str, StringConstraints(strip_whitespace=True)]
_Motif = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class GenerationRequest(BaseModel):
    # Replace a saved description with a new one; for a changed or approved
    # description it is the user's confirmation.
    regenerate: StrictBool


class _PieceChange(BaseModel):
    square: str
    kind: PieceKind
    # Empty for a piece that the user marked without a comment.
    note: _Text


class DescriptionChange(BaseModel):
    """The user's whole version of a description."""

    motifs: list[_Motif]
    pieces: list[_PieceChange]
    approved: StrictBool


def catalog_router(
    openings: list[Opening],
    repertoires: RepertoireStore,
    descriptions: DescriptionStore,
    describer: Assistant,
    games: GameStore,
    settings: CatalogConfig,
    split_move: int,
) -> APIRouter:
    """`describer` records descriptions, each in a conversation of its own.

    `split_move` is the configured `repertoire.split_move`.
    """
    router = APIRouter(prefix="/api/catalog/{opening_id}")

    def find(opening_id: str, variant_id: str) -> tuple[Opening, Variant, chess.Board]:
        """The variant and its catalog position; an unknown one is answered with 404."""
        opening = find_opening(openings, opening_id)
        repertoire = built_repertoire(repertoires, opening)
        variant = repertoire.find_variant(variant_id)
        if variant is None:
            raise HTTPException(404, detail="Nie ma takiego wariantu w repertuarze.")
        position = catalog_position(repertoire, variant, settings.position_move)
        return opening, variant, position

    @router.get("")
    def show_catalog(opening_id: str) -> Catalog:
        opening = find_opening(openings, opening_id)
        repertoire = built_repertoire(repertoires, opening)
        try:
            saved = descriptions.descriptions(opening.id)
        except DataFileError as error:
            raise HTTPException(500, detail=str(error)) from error
        return catalog_of(
            opening, repertoire, games.games(), saved, settings, split_move
        )

    @router.post("/variants/{variant_id}/description")
    async def generate(
        opening_id: str, variant_id: str, request: GenerationRequest
    ) -> EventStream:
        """Answers with the events of the chat."""
        opening, variant, position = find(opening_id, variant_id)
        try:
            saved = descriptions.description(opening.id, variant.id)
        except DataFileError as error:
            raise HTTPException(500, detail=str(error)) from error
        if saved is not None and not request.regenerate:
            if saved.replaced_only_with_confirmation:
                raise HTTPException(
                    409,
                    detail="Ten opis jest zmieniony lub zatwierdzony. Zastąpienie go nowym "
                    "wymaga potwierdzenia.",
                )
            return EventStream(_nothing_to_write())
        recording = DescriptionRecording(
            descriptions, opening.id, variant.id, position, replacing=saved
        )
        context = StudyContext(position, opening, variant, record_description=recording.record)
        answer = describer.ask(CATALOG_DESCRIPTION_REQUEST, context)
        return EventStream(_events_of(answer, recording), on_close=answer.abandon)

    @router.put("/variants/{variant_id}/description")
    def change(opening_id: str, variant_id: str, request: DescriptionChange) -> DescriptionView:
        opening, variant, position = find(opening_id, variant_id)
        content = DescriptionContent.model_validate(request.model_dump(exclude={"approved"}))
        try:
            changed = descriptions.change(
                opening.id, variant.id, content, approved=request.approved
            )
        except DescriptionRejected as error:
            raise HTTPException(422, detail=str(error)) from error
        except DataFileError as error:
            raise HTTPException(500, detail=str(error)) from error
        if changed is None:
            raise HTTPException(404, detail="Ten wariant nie ma jeszcze opisu.")
        return view(changed, position)

    return router


async def _nothing_to_write() -> AsyncIterator[tuple[str, dict]]:
    yield named_event(AnswerCompleted())


async def _events_of(
    answer: Answer, recording: DescriptionRecording
) -> AsyncIterator[tuple[str, dict]]:
    """The events of `answer`, which is complete only if it saved a description."""
    async for event in answer.events():
        if isinstance(event, AnswerCompleted) and not recording.saved:
            if recording.failure is None:
                event = AnswerFailed("failed", "Claude nie zapisał opisu. Spróbuj ponownie.")
            else:
                event = AnswerFailed("not_saved", recording.failure)
        yield named_event(event)

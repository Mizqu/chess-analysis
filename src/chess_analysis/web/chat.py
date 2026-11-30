"""Routes of the conversations with Claude.

The questions about reviewed games, those asked in the opening catalog and the
others each have a conversation of their own, so that none knows what was said in
another.
"""

import asyncio
from typing import Annotated

import chess
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, StrictBool, StringConstraints

from chess_analysis.assistant import Assistant, CatalogContext, StudyContext
from chess_analysis.catalog.descriptions import DescriptionStore, view
from chess_analysis.catalog.position import catalog_position
from chess_analysis.config import Opening
from chess_analysis.game_analysis.analysis_queue import AnalysisQueue
from chess_analysis.game_analysis.review import review_game
from chess_analysis.game_collection.storage import GameStore
from chess_analysis.repertoire.model import Repertoire, Variant
from chess_analysis.repertoire.storage import DataFileError, RepertoireStore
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
    # The reviewed game, which brings its opening with it; null outside a review.
    game_id: str | None = None
    # Asked in the opening catalog: about a variant, which is named with its opening.
    catalog: StrictBool = False


def chat_router(
    assistant: Assistant,
    game_assistant: Assistant,
    catalog_assistant: Assistant,
    openings: list[Opening],
    repertoires: RepertoireStore,
    games: GameStore,
    analyses: AnalysisQueue,
    descriptions: DescriptionStore,
    position_move: int,
) -> APIRouter:
    """`game_assistant` holds the conversation about games, `catalog_assistant` the one
    of the opening catalog and `assistant` the remaining one.

    `position_move` is the configured `catalog.position_move`.
    """
    router = APIRouter(prefix="/api/chat")
    by_id = {opening.id: opening for opening in openings}

    def asked_opening(opening_id: str) -> Opening:
        opening = by_id.get(opening_id)
        if opening is None:
            raise HTTPException(422, detail=f"Nieznany debiut {opening_id!r}.")
        return opening

    def study_context(request: ChatRequest, board: chess.Board) -> StudyContext:
        opening = None
        if request.opening_id is not None:
            opening = asked_opening(request.opening_id)
        variant = None
        if request.variant_id is not None:
            _, variant = _variant(repertoires, opening, request.variant_id)
        return StudyContext(board, opening, variant)

    def catalog_context(
        opening_id: str, variant_id: str, board: chess.Board
    ) -> StudyContext:
        """With the description of the variant as it is saved now."""
        opening = asked_opening(opening_id)
        repertoire, variant = _variant(repertoires, opening, variant_id)
        try:
            saved = descriptions.description(opening.id, variant.id)
        except DataFileError as error:
            raise HTTPException(500, detail=str(error)) from error
        described = None
        if saved is not None:
            described = view(saved, catalog_position(repertoire, variant, position_move))
        return StudyContext(board, opening, variant, catalog=CatalogContext(described))

    def game_context(game_id: str, board: chess.Board) -> StudyContext:
        game = games.game(game_id)
        if game is None:
            raise HTTPException(422, detail="Nie ma takiej partii w zbiorze.")
        try:
            reviewed = review_game(game, analyses.listed(game), by_id, repertoires)
        except DataFileError as error:
            raise HTTPException(500, detail=str(error)) from error
        return StudyContext(board, by_id.get(game.opening_id), None, game=reviewed)

    @router.post("")
    async def ask(request: ChatRequest) -> EventStream:
        board = parse_position(request.fen)
        if request.catalog:
            opening_id, variant_id = request.opening_id, request.variant_id
            if opening_id is None or variant_id is None or request.game_id is not None:
                raise HTTPException(
                    422,
                    detail="Pytanie z katalogu podaje debiut i wariant, a nie podaje partii.",
                )
            # In a thread: the repertoire and the description are read from the disk.
            context = await asyncio.to_thread(catalog_context, opening_id, variant_id, board)
            asked = catalog_assistant
        elif request.game_id is None:
            asked, context = assistant, study_context(request, board)
        elif request.opening_id is None and request.variant_id is None:
            # In a thread: the games are read from the disk.
            context = await asyncio.to_thread(game_context, request.game_id, board)
            asked = game_assistant
        else:
            raise HTTPException(
                422, detail="Pytanie o partię nie podaje debiutu ani wariantu."
            )
        answer = asked.ask(request.message, context)
        # A reader who leaves also stops Claude.
        return EventStream(named_events(answer), on_close=answer.abandon)

    @router.delete("", status_code=204)
    async def start_a_new_conversation(
        game_id: str | None = None, catalog: bool = False
    ) -> None:
        """End one conversation: with `catalog` that of the catalog, with `game_id`
        the one about games, with neither the remaining one."""
        if catalog and game_id is not None:
            raise HTTPException(422, detail="Rozmowa katalogu nie dotyczy partii.")
        if catalog:
            ended = catalog_assistant
        else:
            ended = assistant if game_id is None else game_assistant
        await ended.new_conversation()

    return router


def _variant(
    repertoires: RepertoireStore, opening: Opening | None, variant_id: str
) -> tuple[Repertoire, Variant]:
    """The opening's repertoire and its variant; an unknown one is answered with 422."""
    repertoire = None if opening is None else repertoires.load(opening)
    variant = None if repertoire is None else repertoire.find_variant(variant_id)
    if variant is None:
        raise HTTPException(
            422, detail=f"Nie ma wariantu {variant_id!r} w repertuarze debiutu."
        )
    return repertoire, variant

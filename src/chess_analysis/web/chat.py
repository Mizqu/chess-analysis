"""Routes of the conversations with Claude.

The questions about reviewed games have a conversation apart from the others, so
that neither knows what was said in the other.
"""

import asyncio
from typing import Annotated

import chess
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, StringConstraints

from chess_analysis.assistant import Assistant, StudyContext
from chess_analysis.config import Opening
from chess_analysis.game_analysis.analysis_queue import AnalysisQueue
from chess_analysis.game_analysis.review import review_game
from chess_analysis.game_collection.storage import GameStore
from chess_analysis.repertoire.model import Variant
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


def chat_router(
    assistant: Assistant,
    game_assistant: Assistant,
    openings: list[Opening],
    repertoires: RepertoireStore,
    games: GameStore,
    analyses: AnalysisQueue,
) -> APIRouter:
    """`game_assistant` holds the conversation about games, `assistant` the other one."""
    router = APIRouter(prefix="/api/chat")
    by_id = {opening.id: opening for opening in openings}

    def study_context(request: ChatRequest, board: chess.Board) -> StudyContext:
        opening = None
        if request.opening_id is not None:
            opening = by_id.get(request.opening_id)
            if opening is None:
                raise HTTPException(422, detail=f"Nieznany debiut {request.opening_id!r}.")
        variant = None
        if request.variant_id is not None:
            variant = _variant(repertoires, opening, request.variant_id)
        return StudyContext(board, opening, variant)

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
        if request.game_id is None:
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
    async def start_a_new_conversation(game_id: str | None = None) -> None:
        """With `game_id` the conversation about games ends, without it the other one."""
        await (assistant if game_id is None else game_assistant).new_conversation()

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

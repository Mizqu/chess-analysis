"""Routes that list, save, change and delete the saved lines."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated

import chess
from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, StrictBool

from chess_analysis.config import Opening
from chess_analysis.notation import LineMove, line_moves
from chess_analysis.repertoire.positions import repertoire_positions
from chess_analysis.repertoire.storage import DataFileError, RepertoireStore
from chess_analysis.saved_lines import (
    Context,
    OpeningContext,
    SavedLine,
    SavedLineError,
    SavedLineStore,
    UnknownLine,
)
from chess_analysis.web.openings import find_opening


class NewLine(BaseModel):
    model_config = ConfigDict(extra="forbid")

    context: Context
    # In UCI, from the initial position to the checkpoint.
    path: list[str]
    # In UCI, from the checkpoint onwards.
    moves: list[str]


class LineChange(BaseModel):
    """What is absent or null stays as it is."""

    model_config = ConfigDict(extra="forbid")

    # All moves after the checkpoint, in UCI.
    moves: list[str] | None = None
    # Empty brings the default name back.
    name: str | None = None
    note: str | None = None
    starred: StrictBool | None = None


class SavedLineView(BaseModel):
    id: str
    context: Context
    # From the initial position to the checkpoint.
    path: tuple[LineMove, ...]
    # The checkpoint position.
    fen: str
    # From the checkpoint onwards.
    moves: tuple[LineMove, ...]
    name: str
    note: str
    starred: bool
    created_at: datetime
    # The game ends by its rules after the last move, so no recording continues it.
    game_over: bool


class SavedLineList(BaseModel):
    # Starred lines first, then from the newest.
    lines: list[SavedLineView]


def saved_lines_router(
    openings: list[Opening], repertoires: RepertoireStore, store: SavedLineStore
) -> APIRouter:
    router = APIRouter(prefix="/api/saved-lines")

    @router.get("")
    def list_lines(
        opening_id: str | None = None,
        game_id: Annotated[str | None, Query(min_length=1)] = None,
    ) -> SavedLineList:
        """The lines of one context: give `opening_id` or `game_id`."""
        if (opening_id is None) == (game_id is None):
            raise HTTPException(422, detail="Podaj jedno z: opening_id albo game_id.")
        with _refusals():
            if opening_id is None:
                lines = store.of_game(game_id)
            else:
                opening = find_opening(openings, opening_id)
                positions = repertoire_positions(
                    repertoires.load(opening), repertoires.choices(opening.id)
                )
                lines = store.of_opening(opening.id, positions)
        return SavedLineList(lines=[_describe(line) for line in lines])

    @router.post("", status_code=201)
    def save_line(request: NewLine) -> SavedLineView:
        context = request.context
        known = {opening.id for opening in openings}
        if isinstance(context, OpeningContext) and context.opening_id not in known:
            raise HTTPException(422, detail=f"Nieznany debiut {context.opening_id!r}.")
        with _refusals():
            line = store.create(context, request.path, request.moves)
        return _describe(line)

    @router.patch("/{line_id}")
    def change_line(line_id: str, request: LineChange) -> SavedLineView:
        with _refusals():
            line = store.change(line_id, **dict(request))
        return _describe(line)

    @router.delete("/{line_id}", status_code=204)
    def delete_line(line_id: str) -> Response:
        with _refusals():
            store.delete(line_id)
        return Response(status_code=204)

    return router


@contextmanager
def _refusals() -> Iterator[None]:
    """Answer with the reason why a request about saved lines cannot be met."""
    try:
        yield
    except UnknownLine as error:
        raise HTTPException(404, detail=str(error)) from error
    except SavedLineError as error:
        raise HTTPException(422, detail=str(error)) from error
    except DataFileError as error:
        raise HTTPException(500, detail=str(error)) from error


def _describe(line: SavedLine) -> SavedLineView:
    start = chess.Board()
    checkpoint = line.checkpoint()
    return SavedLineView(
        id=line.id,
        context=line.context,
        path=line_moves(start, checkpoint.move_stack),
        fen=checkpoint.fen(),
        moves=line_moves(checkpoint, [chess.Move.from_uci(uci) for uci in line.moves]),
        name=line.title(),
        note=line.note,
        starred=line.starred,
        created_at=line.created_at,
        game_over=line.ends_the_game(),
    )

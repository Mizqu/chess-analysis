"""The route of the search of the collected games for a position."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from chess_analysis.catalog.variant_games import Record
from chess_analysis.game_collection.games import Color, UserResult
from chess_analysis.move_classification import Category
from chess_analysis.position_search import Match, PositionSearch, SearchState
from chess_analysis.repertoire.storage import DataFileError
from chess_analysis.web.notation import parse_position


class Opponent(BaseModel):
    username: str
    rating: int


class ContinuedMove(BaseModel):
    san: str
    # Null unless the game's analysis is ready.
    category: Category | None


class PositionGame(BaseModel):
    uuid: str
    # Seconds since 1970 in UTC.
    end_time: int
    time_class: str
    opponent: Opponent
    # The user's.
    result: UserResult
    # The first ply that led to the position, and the number of that move.
    ply: int
    move_number: int
    # Null when the game ended there, and when its record cannot be read further.
    next_move: ContinuedMove | None
    ended: bool


class PositionGames(BaseModel):
    state: SearchState
    days: int
    max_move: int
    # "YYYY-MM".
    missing_months: list[str]
    record: Record
    # Newest first.
    games: list[PositionGame]


def position_games_router(search: PositionSearch) -> APIRouter:
    router = APIRouter(prefix="/api/position-games")

    @router.get("")
    def find_games(fen: str, color: Color, exclude: str | None = None) -> PositionGames:
        """`exclude` is the uuid of a game to leave out."""
        board = parse_position(fen)
        try:
            result = search.find(board, color, exclude=exclude)
        except DataFileError as error:
            raise HTTPException(500, detail=str(error)) from error
        return PositionGames(
            state=result.state,
            days=result.days,
            max_move=result.max_move,
            missing_months=list(result.missing_months),
            record=result.record,
            games=[_described(match) for match in result.games],
        )

    return router


def _described(match: Match) -> PositionGame:
    game, played = match.game, match.next_move
    opponent = game.black if game.color == "white" else game.white
    return PositionGame(
        uuid=game.uuid,
        end_time=game.end_time,
        time_class=game.time_class,
        opponent=Opponent(username=opponent.username, rating=opponent.rating),
        result=game.result,
        ply=match.ply,
        move_number=match.move_number,
        next_move=None
        if played is None
        else ContinuedMove(san=played.san, category=played.category),
        ended=match.ended,
    )

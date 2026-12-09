"""A collected game as it is reviewed (specification 4.11): its moves with what the
analysis found in them, and where it leaves the repertoire of its opening.
"""

from collections.abc import Mapping
from dataclasses import dataclass

import chess
from pydantic import BaseModel

from chess_analysis.config import Opening
from chess_analysis.game_analysis.departure import Departure, find_departure
from chess_analysis.game_analysis.game_moves import GameRecord, read_game
from chess_analysis.game_analysis.move_times import spent_times
from chess_analysis.game_collection.analyses import GameAnalysis
from chess_analysis.game_collection.games import Game, ListedGame
from chess_analysis.move_classification import Category
from chess_analysis.notation import line_moves
from chess_analysis.repertoire.storage import RepertoireStore
from chess_analysis.time_control import increment_per_move


class GameMove(BaseModel):
    uci: str
    san: str
    # The position after the move.
    fen: str
    # The seconds on the mover's clock after the move; null when the game has none.
    clock: float | None
    # The seconds the mover thought over the move, from the clocks and the increment of
    # the game's time control; null where either is unknown (specification 4.11).
    spent: float | None
    # Both null unless the analysis is ready.
    category: Category | None
    loss: float | None


@dataclass(frozen=True)
class ReviewedGame:
    # The game as the list shows it, with how far its analysis is.
    entry: ListedGame
    # From the initial position.
    moves: tuple[GameMove, ...]
    # The ready analysis; None unless there is one.
    analysis: GameAnalysis | None
    # Follows the repertoire as it is now. None for a game of no opening, of an
    # opening that is not built, and for one too short to be analysed.
    departure: Departure | None


def review_game(
    game: Game,
    entry: ListedGame,
    openings: Mapping[str, Opening],
    repertoires: RepertoireStore,
) -> ReviewedGame:
    """The review of `game`, listed as `entry`. `openings` are the configured ones by id.

    Raises `DataFileError` when the saved choices of its opening cannot be read.
    """
    record = read_game(game.pgn)
    analysis = game.analysis
    # The analysis whose result can be shown.
    found = analysis if analysis is not None and analysis.state == "ready" else None
    departure = None
    opening = openings.get(game.opening_id)
    if opening is not None and entry.analysis_state != "skipped":
        if found is None:
            best_moves = [None] * (len(record.moves) + 1)
        else:
            best_moves = [position.best for position in found.positions]
        choices = repertoires.choices(opening.id)
        departure = find_departure(
            opening,
            repertoires.load(opening),
            {position: choice.move for position, choice in choices.items()},
            [played.move for played in record.moves],
            best_moves,
        )
    return ReviewedGame(entry, _judged_moves(record, found, game.time_control), found, departure)


def _judged_moves(
    record: GameRecord, analysis: GameAnalysis | None, time_control: str
) -> tuple[GameMove, ...]:
    """The moves of a game, judged when there is a ready `analysis`."""
    named = line_moves(chess.Board(), [played.move for played in record.moves])
    judged = [None] * len(named) if analysis is None else analysis.moves
    spent = spent_times(
        [played.clock for played in record.moves], increment_per_move(time_control)
    )
    return tuple(
        GameMove(
            uci=move.uci,
            san=move.san,
            fen=move.fen,
            clock=played.clock,
            spent=thought,
            category=None if found is None else found.category,
            loss=None if found is None else found.loss,
        )
        for move, played, found, thought in zip(
            named, record.moves, judged, spent, strict=True
        )
    )

"""The user's games in the variants of an opening: which they are and how they ended.

A game belongs to an opening and, with its variant key, to the variant of that name.
"""

from collections.abc import Iterable

from pydantic import BaseModel, ConfigDict

from chess_analysis.game_collection.games import Game, GameSummary
from chess_analysis.game_collection.moves import main_line_moves
from chess_analysis.repertoire.variants import PlayedGame


class Record(BaseModel):
    """How the user's games ended, from the user's side."""

    model_config = ConfigDict(frozen=True)

    wins: int
    draws: int
    losses: int


def games_by_key[Played: GameSummary](
    games: Iterable[Played], opening_id: str
) -> dict[str, list[Played]]:
    """The games of the opening by their variant keys; a game without a key is left out."""
    found: dict[str, list[Played]] = {}
    for game in games:
        if game.opening_id == opening_id and game.variant_key is not None:
            found.setdefault(game.variant_key, []).append(game)
    return found


def record(games: Iterable[GameSummary]) -> Record:
    results = [game.result for game in games]
    return Record(
        wins=results.count("win"),
        draws=results.count("draw"),
        losses=results.count("loss"),
    )


def played_games(games: Iterable[Game], opening_id: str) -> list[PlayedGame]:
    """The games of the opening as a build of its repertoire reads them."""
    return [
        PlayedGame(key, main_line_moves(game.pgn))
        for key, found in games_by_key(games, opening_id).items()
        for game in found
    ]

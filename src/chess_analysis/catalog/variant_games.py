"""The user's games in the variants of an opening: which they are and how they ended.

A game belongs to an opening and, with its variant key, to the variant of that name.
A key counts only while the `repertoire.split_move` that gave it is the configured one.
"""

from collections.abc import Iterable

from pydantic import BaseModel, ConfigDict

from chess_analysis.game_analysis.game_moves import read_game
from chess_analysis.game_collection.games import Game, GameSummary
from chess_analysis.repertoire.variants import PlayedGame


class Record(BaseModel):
    """How the user's games ended, from the user's side."""

    model_config = ConfigDict(frozen=True)

    wins: int
    draws: int
    losses: int


def games_by_key(
    games: Iterable[Game], opening_id: str, split_move: int
) -> dict[str, list[Game]]:
    """The games of the opening by their variant keys.

    A game without a key, or with one that another split move than `split_move` gave,
    is left out.
    """
    found: dict[str, list[Game]] = {}
    for game in games:
        if (
            game.opening_id == opening_id
            and game.variant_key is not None
            and game.variant_split_move == split_move
        ):
            found.setdefault(game.variant_key, []).append(game)
    return found


def record(games: Iterable[GameSummary]) -> Record:
    results = [game.result for game in games]
    return Record(
        wins=results.count("win"),
        draws=results.count("draw"),
        losses=results.count("loss"),
    )


def played_games(
    games: Iterable[Game], opening_id: str, split_move: int
) -> list[PlayedGame]:
    """The games of the opening as a build of its repertoire reads them.

    They are those that `games_by_key` keeps.
    """
    return [
        PlayedGame(key, tuple(played.move for played in read_game(game.pgn).moves))
        for key, found in games_by_key(games, opening_id, split_move).items()
        for game in found
    ]

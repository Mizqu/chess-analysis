"""The catalog of an opening: a card for each variant, and the variants still missing."""

from collections.abc import Iterable, Mapping
from typing import Literal

from pydantic import BaseModel, ConfigDict

from chess_analysis.catalog.descriptions import Description, DescriptionView, view
from chess_analysis.catalog.position import catalog_line, catalog_position
from chess_analysis.catalog.variant_games import Record, games_by_key, record
from chess_analysis.config import CatalogConfig, Opening
from chess_analysis.game_collection.games import Game
from chess_analysis.notation import LineMove
from chess_analysis.repertoire.model import Repertoire
from chess_analysis.repertoire.variants import frequent_keys


class _Record(BaseModel):
    model_config = ConfigDict(frozen=True)


class CatalogVariant(_Record):
    id: str
    name: str
    share: float
    # The user's games added the variant to the repertoire.
    from_own_games: bool
    # The user's games in the variant.
    games: int
    record: Record
    # From the initial position to the catalog position.
    moves: tuple[LineMove, ...]
    # The catalog position.
    fen: str
    description: DescriptionView | None


class RebuildSuggestion(_Record):
    """A variant that a rebuild would add, because enough games have taken it."""

    name: str
    games: int


class Catalog(_Record):
    opening_id: str
    name: str
    color: Literal["white", "black"]
    variants: tuple[CatalogVariant, ...]
    # The variants of the most games first.
    rebuild_suggestions: tuple[RebuildSuggestion, ...]


def catalog_of(
    opening: Opening,
    repertoire: Repertoire,
    games: Iterable[Game],
    descriptions: Mapping[str, Description],
    settings: CatalogConfig,
    split_move: int,
) -> Catalog:
    """The catalog of `opening`, whose built repertoire is `repertoire`.

    `games` are the games of the collection, and `descriptions` the saved ones by
    variant id. `split_move` is the configured `repertoire.split_move`.
    """
    by_key = games_by_key(games, opening.id, split_move)
    cards = []
    for variant in repertoire.variants:
        taken = by_key.get(variant.name, [])
        position = catalog_position(repertoire, variant, settings.position_move)
        saved = descriptions.get(variant.id)
        cards.append(
            CatalogVariant(
                id=variant.id,
                name=variant.name,
                share=variant.share,
                from_own_games=variant.from_own_games,
                games=len(taken),
                record=record(taken),
                moves=catalog_line(repertoire, variant, settings.position_move),
                fen=position.fen(),
                description=None if saved is None else view(saved, position),
            )
        )
    built = {variant.name for variant in repertoire.variants}
    keys = (key for key, found in by_key.items() for _ in found)
    return Catalog(
        opening_id=opening.id,
        name=opening.name,
        color=opening.color,
        variants=tuple(cards),
        rebuild_suggestions=tuple(
            RebuildSuggestion(name=key, games=count)
            for key, count in frequent_keys(keys, settings.min_own_games)
            if key not in built
        ),
    )

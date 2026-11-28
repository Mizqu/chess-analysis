"""Write a repertoire as PGN, one game per variant (specification 4.9).

A game goes from the initial position along the main line to the target position.
Each mistake of the opponent is a variation beside the main-line move of its
position, even when it is that move, and goes on with the punishment. A variation
cannot stand where the main line has no move, so a mistake in the target position
follows a repetition of the last move.
"""

import chess
import chess.pgn

from chess_analysis.repertoire.model import Mistake, Repertoire, Variant

# A repertoire is not a played game.
_RESULT = "*"
# PGN cannot escape the brace that ends a comment, and some readers trip over the other one.
_WITHOUT_BRACES = str.maketrans("{}", "()")


def repertoire_pgn(repertoire: Repertoire, opening_name: str) -> str:
    """The text of the PGN file of `repertoire`, with its games in the order of the variants."""
    games = (_game(repertoire, variant, opening_name) for variant in repertoire.variants)
    # The exporter wraps the moves into short lines, unlike `str(game)`.
    return "\n".join(f"{game.accept(chess.pgn.StringExporter())}\n" for game in games)


def _game(repertoire: Repertoire, variant: Variant, opening_name: str) -> chess.pgn.Game:
    game = chess.pgn.Game()
    game.headers["Event"] = f"{opening_name} - {variant.name}"
    game.headers["Result"] = _RESULT
    # The nodes of the positions from the initial one to the target position.
    nodes: list[chess.pgn.GameNode] = [game]
    for move in (*repertoire.opening_moves, *variant.moves):
        nodes.append(nodes[-1].add_variation(chess.Move.from_uci(move.uci)))
    # The main line is complete before any variation, so that it stays the first one.
    for mistake in variant.mistakes:
        _add_mistake(nodes[len(repertoire.opening_moves) + mistake.ply], mistake)
    nodes[-1].comment = _target_comment(variant)
    return game


def _add_mistake(position: chess.pgn.GameNode, mistake: Mistake) -> None:
    move = chess.Move.from_uci(mistake.move.uci)
    on_main_line = not position.is_end() and position.variations[0].move == move
    if position.is_end():
        position = position.parent.add_variation(position.move)
    branch = position.add_variation(move, comment=_mistake_comment(mistake, on_main_line))
    for reply in mistake.punishment:
        branch = branch.add_variation(chess.Move.from_uci(reply.uci))


def _mistake_comment(mistake: Mistake, on_main_line: bool) -> str:
    kind = " (ruch z linii głównej)" if on_main_line else ""
    share = _decimal(mistake.share * 100, places=0)
    loss = _decimal(mistake.loss, places=2)
    return f"Błąd przeciwnika{kind}: udział {share}%, strata {loss}."


def _target_comment(variant: Variant) -> str:
    low_data = " (mało danych)" if variant.low_data else ""
    comment = f"Pozycja docelowa{low_data}."
    if variant.explanation:
        explanation = variant.explanation.translate(_WITHOUT_BRACES)
        comment += f"\n\nWyjaśnienie Claude'a:\n{explanation}"
    return comment


def _decimal(value: float, *, places: int) -> str:
    """The number as written in Polish."""
    return f"{value:.{places}f}".replace(".", ",")

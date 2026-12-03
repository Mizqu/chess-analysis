"""Game pages of chess.com and the archive records of the same games (tests/data)."""

import io
import json
from pathlib import Path

import chess
import chess.pgn

DIRECTORY = Path(__file__).parent / "data" / "chess_com_game_page"
# The account of the games that are the user's; the other games are of public players.
USER = "Test-Player"


def numbers() -> list[int]:
    """The numbers of all the games, ascending."""
    return sorted(int(path.name.split(".")[0]) for path in DIRECTORY.glob("*.page.json"))


def page(number: int) -> dict:
    """The `game` object of the page's response, as chess.com sent it."""
    return json.loads((DIRECTORY / f"{number}.page.json").read_text(encoding="utf-8"))["game"]


def archive(number: int) -> dict:
    """The record of the same game in the monthly archive."""
    return json.loads((DIRECTORY / f"{number}.archive.json").read_text(encoding="utf-8"))


def standard_user_games() -> list[int]:
    """The numbers of the games that the application stores."""
    return [
        number
        for number in numbers()
        if archive(number)["rules"] == "chess"
        and USER in (archive(number)["white"]["username"], archive(number)["black"]["username"])
    ]


def moves_of(pgn: str) -> list[chess.Move]:
    game = chess.pgn.read_game(io.StringIO(pgn))
    return [node.move for node in game.mainline()]

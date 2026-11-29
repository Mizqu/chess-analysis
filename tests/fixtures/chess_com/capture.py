"""Recreate the chess.com fixture in this directory from the real public API.

Run from the repository root:

    python tests/fixtures/chess_com/capture.py

It keeps a few games of a closed month, so a later run asks for the same games:
for each colour of the player, the first win, loss and draw that the month has.

Opponents are anonymised before writing: their names, ids and profile addresses
are replaced, and so are the id and address of each game, which would lead to
them. The ETag and everything else stay as chess.com sent it.

It lives next to the fixture and needs only the standard library, because it is
test data tooling and not part of the application.
"""

import json
import urllib.request
from pathlib import Path

PLAYER = "test-player"
URL = f"https://api.chess.com/pub/player/{PLAYER}/games/2026/10"
USER_AGENT = "chess-com-fixture-capture"
# The PGN headers that name a player.
NAMING_HEADERS = ("[White ", "[Black ", "[Termination ")


def outcome(game, color, other):
    if game[color]["result"] == "win":
        return "win"
    return "loss" if game[other]["result"] == "win" else "draw"


def picked(games):
    """The first game of every colour of the player and outcome."""
    first = {}
    for game in games:
        color, other = ("white", "black")
        if game["black"]["username"].lower() == PLAYER:
            color, other = other, color
        first.setdefault((color, outcome(game, color, other)), game)
    return sorted(first.values(), key=lambda game: game["end_time"])


def anonymised(game, number):
    color = "white" if game["black"]["username"].lower() == PLAYER else "black"
    opponent = game[color]
    name = opponent["username"]
    alias = f"opponent-{number}"
    game_id = game["url"].rsplit("/", 1)[1]
    url = game["url"].removesuffix(game_id) + str(number)

    lines = []
    for line in game["pgn"].split("\n"):
        if line.startswith(NAMING_HEADERS):
            line = line.replace(name, alias)
        elif line.startswith("[Link "):
            line = line.replace(game["url"], url)
        lines.append(line)

    replaced = {
        **game,
        "url": url,
        "uuid": f"00000000-0000-4000-8000-{number:012}",
        "pgn": "\n".join(lines),
        color: {
            **opponent,
            "username": alias,
            "@id": f"https://api.chess.com/pub/player/{alias}",
            "uuid": f"00000000-0000-4000-9000-{number:012}",
        },
    }
    written = json.dumps(replaced).lower()
    for secret in (name, game_id, game["uuid"], opponent["uuid"]):
        if secret.lower() in written:
            raise SystemExit(f"game {number}: a value that identifies the opponent is left")
    return replaced


def main():
    request = urllib.request.Request(URL, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        status, headers, body = response.status, response.headers, json.load(response)
    games = [anonymised(game, number) for number, game in enumerate(picked(body["games"]), start=1)]
    fixture = {
        "request": {"url": URL},
        "status": status,
        "content_type": headers["Content-Type"],
        "etag": headers["ETag"],
        "body": {"games": games},
    }
    path = Path(__file__).with_name("month_archive.json")
    path.write_text(json.dumps(fixture, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"{path.name}: {len(games)} of {len(body['games'])} games")


if __name__ == "__main__":
    main()

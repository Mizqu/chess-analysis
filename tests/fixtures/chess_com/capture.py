"""Recreate the chess.com fixture in this directory from the real public API.

Run from the repository root, with the chess.com account whose games to keep:

    python tests/fixtures/chess_com/capture.py <account>

It keeps a few games of a closed month, so a later run asks for the same games:
for each colour of the player, the first win, loss and draw that the month has.

Both players are anonymised before writing. The account becomes `PSEUDONYM`, with a
made-up uuid, in the games and in the address of the request. Opponents' names, ids
and profile addresses are replaced, and so are the id and address of each game,
which would lead to them. The ETag and everything else stay as chess.com sent it.

It lives next to the fixture and needs only the standard library, because it is
test data tooling and not part of the application.
"""

import json
import sys
import urllib.request
from pathlib import Path

PSEUDONYM = "Test-Player"
PSEUDONYM_UUID = "00000000-0000-4000-c000-000000000001"
MONTH = "2026/10"
PROFILE = "https://api.chess.com/pub/player/{}"
USER_AGENT = "chess-com-fixture-capture"
# The PGN headers that name a player.
NAMING_HEADERS = ("[White ", "[Black ", "[Termination ")


def outcome(game, color, other):
    if game[color]["result"] == "win":
        return "win"
    return "loss" if game[other]["result"] == "win" else "draw"


def picked(games, player):
    """The first game of every colour of the player and outcome."""
    first = {}
    for game in games:
        color, other = ("white", "black")
        if game["black"]["username"].lower() == player:
            color, other = other, color
        first.setdefault((color, outcome(game, color, other)), game)
    return sorted(first.values(), key=lambda game: game["end_time"])


def anonymised(game, number, player):
    color, own_color = ("white", "black")
    if game["white"]["username"].lower() == player:
        color, own_color = own_color, color
    opponent, own = game[color], game[own_color]
    name = opponent["username"]
    alias = f"opponent-{number}"
    game_id = game["url"].rsplit("/", 1)[1]
    url = game["url"].removesuffix(game_id) + str(number)

    lines = []
    for line in game["pgn"].split("\n"):
        if line.startswith(NAMING_HEADERS):
            line = line.replace(name, alias).replace(own["username"], PSEUDONYM)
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
            "@id": PROFILE.format(alias),
            "uuid": f"00000000-0000-4000-9000-{number:012}",
        },
        own_color: {
            **own,
            "username": PSEUDONYM,
            "@id": PROFILE.format(PSEUDONYM.lower()),
            "uuid": PSEUDONYM_UUID,
        },
    }
    written = json.dumps(replaced).lower()
    for secret in (name, player, game_id, game["uuid"], opponent["uuid"], own["uuid"]):
        if secret.lower() in written:
            raise SystemExit(f"game {number}: a value that identifies a player is left")
    return replaced


def main():
    player = sys.argv[1].lower()
    url = f"{PROFILE.format(player)}/games/{MONTH}"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        status, headers, body = response.status, response.headers, json.load(response)
    games = [
        anonymised(game, number, player)
        for number, game in enumerate(picked(body["games"], player), start=1)
    ]
    fixture = {
        "request": {"url": f"{PROFILE.format(PSEUDONYM.lower())}/games/{MONTH}"},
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

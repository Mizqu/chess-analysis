"""Recreate the explorer fixtures in this directory from the real Lichess API.

Run from the repository root, with a Lichess token in LICHESS_TOKEN:

    python tests/fixtures/explorer/capture.py [file name without .json ...]

Without names every fixture is recorded again; names limit the run to those fixtures.
Names that start with `masters_` come from the masters database.

Player data is removed before writing: no game is requested, and the game attached
to a move is replaced with null. The token is sent only in the request header.
`until` closes the date range, so a later run asks for the same games.

It lives next to the fixtures and needs only the standard library, because it is
test data tooling and not part of the application.
"""

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

URL = "https://explorer.lichess.org/lichess"
FILTERS = {
    "variant": "standard",
    "ratings": "1200,1400",
    "speeds": "blitz,rapid",
    "until": "2026-10",
    # The default of 12 moves leaves games out of the per-move counts.
    "moves": 250,
    "topGames": 0,
    "recentGames": 0,
}
# File name -> position.
POSITIONS = {
    # 1.c4
    "english_start": "rnbqkbnr/pppppppp/8/8/2P5/8/PP1PPPPP/RNBQKBNR b KQkq - 0 1",
    # 1.e4 c6
    "caro_kann_start": "rnbqkbnr/pp1ppppp/2p5/8/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2",
    # 1.e4 c6 2.d4 d5 3.e5 Bf5 4.Nf3 e6 5.Be2 c5: castling is written e1h1
    "castling": "rn1qkbnr/pp3ppp/4p3/2ppPb2/3P4/5N2/PPP1BPPP/RNBQK2R w KQkq - 0 6",
    # 1.c4 b6 2.h4 h5 3.a4 a5: a few games and no opening name
    "unnamed_position": "rnbqkbnr/2ppppp1/1p6/p6p/P1P4P/8/1P1PPPP1/RNBQKBNR w KQkq - 0 4",
    # 1.a3 a6 2.h3 h6 3.a4 h5 4.Ra3 Rh6 5.Rg3 Ra7 6.Rb3 Rg6
    "no_games": "1nbqkbn1/rpppppp1/p5r1/7p/P7/1R5P/1PPPPPP1/1NBQKBNR w K - 6 7",
}
MASTERS_URL = "https://explorer.lichess.org/masters"
# The masters database has no rating, speed or variant filters; `until` is a year.
MASTERS_FILTERS = {"until": 2025, "moves": 250, "topGames": 0}
MASTERS_POSITIONS = {
    "masters_start": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
    # The position of `castling`, where castling is also written e1h1.
    "masters_castling": POSITIONS["castling"],
}
# Asked without a token. The position must be one that is never asked with a token:
# the CDN in front of the explorer answers a cached URL with 200 even without one.
UNAUTHORIZED_POSITION = "rnbqkbnr/1ppppp1p/p7/6p1/2P4P/7N/PP1PPPP1/RNBQKB1R b KQkq - 1 3"
PAUSE_SECONDS = 2.5


def request(url, filters, fen, token):
    params = {**filters, "fen": fen}
    headers = {"User-Agent": "explorer-fixture-capture"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    query = urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{url}?{query}", headers=headers), timeout=60) as response:
            status, content_type, text = response.status, response.headers["Content-Type"], response.read()
    except urllib.error.HTTPError as error:
        status, content_type, text = error.code, error.headers["Content-Type"], error.read()
    time.sleep(PAUSE_SECONDS)
    record = {"url": url, "params": params, "authorized": bool(token)}
    return record, status, content_type, text.decode("utf-8")


def without_player_data(body):
    for games in ("topGames", "recentGames"):
        if games in body:
            body[games] = []
    for move in body["moves"]:
        move["game"] = None
    return body


def write(name, fixture):
    path = Path(__file__).with_name(f"{name}.json")
    path.write_text(json.dumps(fixture, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"{path.name}: status {fixture['status']}")


def main():
    token = os.environ["LICHESS_TOKEN"]
    sources = {name: (URL, FILTERS, fen) for name, fen in POSITIONS.items()}
    for name, fen in MASTERS_POSITIONS.items():
        sources[name] = (MASTERS_URL, MASTERS_FILTERS, fen)
    names = sys.argv[1:] or [*sources, "unauthorized"]
    if unknown := set(names) - set(sources) - {"unauthorized"}:
        raise SystemExit(f"unknown fixtures: {', '.join(sorted(unknown))}")
    for name in names:
        if name == "unauthorized":
            record, status, content_type, text = request(URL, FILTERS, UNAUTHORIZED_POSITION, None)
            if status != 401:
                raise SystemExit(f"unauthorized: expected status 401, got {status}")
            body = text
        else:
            record, status, content_type, text = request(*sources[name], token)
            if status != 200:
                raise SystemExit(f"{name}: expected status 200, got {status}")
            body = without_player_data(json.loads(text))
        write(name, {"request": record, "status": status, "content_type": content_type, "body": body})


if __name__ == "__main__":
    main()

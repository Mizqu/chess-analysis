"""chess.com behind a transport, and the games that it can be made to report."""

import hashlib
import json
import time
from datetime import UTC, datetime

import chess
import httpx

USERNAME = "Test-Player"
_PAGE_PATH = "/callback/live/game/"
# What chess.com answers to the page of a game that is still on (research note of the import).
GAME_NOT_FOUND = {"message": "Game is not found."}
_RESULT_CODES = {"win": ("win", "resigned"), "loss": ("resigned", "win"), "draw": ("agreed", "agreed")}


def archive_game(
    number: int,
    *,
    ended: datetime = datetime(2026, 11, 10, 18, 30, tzinfo=UTC),
    color: str = "white",
    result: str = "win",
    time_class: str = "blitz",
    rules: str = "chess",
) -> dict:
    """A game of `USERNAME` as an archive reports it; `result` is the user's."""
    own, other = _RESULT_CODES[result]
    user = {"username": USERNAME, "rating": 1000, "result": own}
    opponent = {"username": f"opponent-{number}", "rating": 1100, "result": other}
    return {
        "uuid": f"00000000-0000-4000-8000-{number:012}",
        "url": f"https://www.chess.com/game/live/{number}",
        "end_time": int(ended.timestamp()),
        "time_class": time_class,
        "time_control": "180",
        "rated": True,
        "rules": rules,
        "initial_setup": chess.STARTING_FEN,
        "white": user if color == "white" else opponent,
        "black": opponent if color == "white" else user,
        "pgn": "1. e4 e5 *",
    }


class ChessComSubstitute:
    """Answers with queued replies first, then a game page of `pages` with its reply, a
    month of `month_replies` with its reply, and the rest from `months`, with ETags and 304.

    A game page that `pages` lacks is answered as chess.com answers one that is still on.
    """

    def __init__(self) -> None:
        # The entries of each month's archive, by "YYYY-MM"; a month not named has none.
        self.months: dict[str, list] = {}
        self.known_user = True
        self.replies: list[httpx.Response | Exception] = []
        # What answers a month, by "YYYY-MM", each time it is asked for.
        self.month_replies: dict[str, httpx.Response | Exception] = {}
        # What answers the page of a game, by its number, each time it is asked for.
        self.pages: dict[int, httpx.Response | Exception] = {}
        # How long an answer about a game page takes, in seconds.
        self.page_delay = 0.0
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.replies:
            reply = self.replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply
        if request.url.path.startswith(_PAGE_PATH):
            time.sleep(self.page_delay)
            number = int(request.url.path.removeprefix(_PAGE_PATH))
            reply = self.pages.get(number, httpx.Response(404, json=GAME_NOT_FOUND))
            if isinstance(reply, Exception):
                raise reply
            return reply
        if request.url.path.endswith("/games/archives"):
            if not self.known_user:
                return httpx.Response(404, json={"code": 0, "message": "User not found."})
            return httpx.Response(200, json={"archives": []})
        month = "-".join(request.url.path.split("/")[-2:])
        if month in self.month_replies:
            reply = self.month_replies[month]
            if isinstance(reply, Exception):
                raise reply
            return reply
        content = json.dumps({"games": self.months.get(month, [])}).encode()
        etag = f'W/"{hashlib.md5(content).hexdigest()}"'
        if request.headers.get("If-None-Match") == etag:
            return httpx.Response(304, headers={"ETag": etag})
        return httpx.Response(200, content=content, headers={"ETag": etag})

    def asked_pages(self) -> list[int]:
        """The numbers of the games whose pages were asked for, in order."""
        return [
            int(request.url.path.removeprefix(_PAGE_PATH))
            for request in self.requests
            if request.url.path.startswith(_PAGE_PATH)
        ]

    def asked_months(self) -> list[str]:
        """The months asked for, in order, as "YYYY-MM"."""
        paths = [request.url.path for request in self.requests]
        return [
            "-".join(path.split("/")[-2:])
            for path in paths
            if not path.endswith("/archives") and not path.startswith(_PAGE_PATH)
        ]

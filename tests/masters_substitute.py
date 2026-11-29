"""A stand-in for the masters database of the Lichess Opening Explorer."""

import threading

import chess
import httpx


class Masters:
    """The masters database: described positions; every other one has no games."""

    def __init__(self) -> None:
        self.bodies: dict[str, dict] = {}
        # The position of every request, in order.
        self.requests: list[str] = []
        # Returned or raised instead of the answer for a position.
        self.failures: dict[str, httpx.Response | Exception] = {}
        # Cleared by a test that wants the answers to wait.
        self.open = threading.Event()
        self.open.set()

    def add(self, line: str, **moves: int) -> None:
        """Describe the moves played after `line` and the number of games of each."""
        board = chess.Board()
        for san in line.split():
            board.push_san(san)
        counts = {"white": 0, "black": 0, "opening": None}
        described = [
            {**counts, "uci": board.parse_san(san).uci(), "draws": games}
            for san, games in moves.items()
        ]
        total = sum(moves.values())
        self.bodies[board.epd()] = {**counts, "draws": total, "moves": described}

    def follow(self, line: str) -> None:
        """Make every move of `line` one that the database knows well."""
        played: list[str] = []
        for san in line.split():
            self.add(" ".join(played), **{san: 1000})
            played.append(san)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/masters"
        position = chess.Board(request.url.params["fen"]).epd()
        self.requests.append(position)
        assert self.open.wait(timeout=10)
        if (failure := self.failures.get(position)) is not None:
            if isinstance(failure, Exception):
                raise failure
            return failure
        empty = {"white": 0, "draws": 0, "black": 0, "opening": None, "moves": []}
        return httpx.Response(200, json=self.bodies.get(position, empty))

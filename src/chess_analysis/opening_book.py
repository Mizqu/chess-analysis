"""Tell which moves of a game are book moves (specification 4.4.2).

A move is a book move while every move before it, from the initial position, was
one and enough master games continue with it. The book of a path ends once: no
move after the first one outside it is a book move, even in a known position, and
the masters database is not asked about those moves.
"""

import logging
from collections.abc import Sequence
from enum import Enum, auto

import chess

from chess_analysis.explorer import Explorer, ExplorerError

_log = logging.getLogger(__name__)


class BookStatus(Enum):
    BOOK = auto()
    OUT_OF_BOOK = auto()
    # The masters database was not available, so nobody can tell.
    UNKNOWN = auto()


class OpeningBook:
    """The moves that at least `min_games` master games played.

    Safe to share between threads, like the explorer it asks.
    """

    def __init__(self, explorer: Explorer, min_games: int) -> None:
        self._explorer = explorer
        self._min_games = min_games

    def statuses(self, path: Sequence[chess.Move]) -> tuple[BookStatus, ...]:
        """The status of every move of `path`, legal moves from the initial position.

        The call can block for the pauses between explorer requests; positions in
        the explorer's cache are answered without them.
        """
        board = chess.Board()
        statuses: list[BookStatus] = []
        for move in path:
            status = self._status(board, move)
            if status is not BookStatus.BOOK:
                # The book ends here, and every later move shares the answer.
                return (*statuses, *[status] * (len(path) - len(statuses)))
            statuses.append(status)
            board.push(move)
        return tuple(statuses)

    def _status(self, board: chess.Board, move: chess.Move) -> BookStatus:
        """The status of `move` on `board`, reached through book moves only."""
        try:
            masters = self._explorer.master_statistics(board)
        except ExplorerError as error:
            _log.warning("Brak danych o teorii dla pozycji %s: %s", board.fen(), error)
            return BookStatus.UNKNOWN
        games = next((entry.games for entry in masters.moves if entry.uci == move.uci()), 0)
        return BookStatus.BOOK if games >= self._min_games else BookStatus.OUT_OF_BOOK

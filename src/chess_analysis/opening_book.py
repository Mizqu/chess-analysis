"""Tell which moves of a game are book moves (specification 4.4.2).

A move is a book move while every move before it, from the initial position, was
one and enough master games continue with it. The book of a path ends once: no
move after the first one outside it is a book move, even in a known position, and
the masters database is not asked about those moves.
"""

import logging
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import Enum, auto

import chess

from chess_analysis.explorer import Explorer, ExplorerError, PositionStatistics

_THREAD_NAME = "opening-book"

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
        return self._walk(path, self._explorer.master_statistics)

    def cached_statuses(self, path: Sequence[chess.Move]) -> tuple[BookStatus, ...] | None:
        """As `statuses`, from the explorer's cache alone and so without a wait.

        None when the cache does not hold enough to tell.
        """
        return self._walk(path, self._explorer.cached_master_statistics)

    def statuses_while(
        self, path: Sequence[chess.Move], wanted: Callable[[], bool]
    ) -> tuple[BookStatus, ...] | None:
        """As `statuses`, but no further position is asked once `wanted` returns False.

        None then.
        """

        def ask(board: chess.Board) -> PositionStatistics | None:
            return self._explorer.master_statistics(board) if wanted() else None

        return self._walk(path, ask)

    def _walk(
        self,
        path: Sequence[chess.Move],
        find: Callable[[chess.Board], PositionStatistics | None],
    ) -> tuple[BookStatus, ...] | None:
        """The statuses along `path`, or None when `find` has no answer for a position."""
        board = chess.Board()
        statuses: list[BookStatus] = []
        for move in path:
            status = self._status(board, move, find)
            if status is None:
                return None
            if status is not BookStatus.BOOK:
                # The book ends here, and every later move shares the answer.
                return (*statuses, *[status] * (len(path) - len(statuses)))
            statuses.append(status)
            board.push(move)
        return tuple(statuses)

    def _status(
        self,
        board: chess.Board,
        move: chess.Move,
        find: Callable[[chess.Board], PositionStatistics | None],
    ) -> BookStatus | None:
        """The status of `move` on `board`, reached through book moves only."""
        try:
            masters = find(board)
        except ExplorerError as error:
            _log.warning("Brak danych o teorii dla pozycji %s: %s", board.fen(), error)
            return BookStatus.UNKNOWN
        if masters is None:
            return None
        games = next((entry.games for entry in masters.moves if entry.uci == move.uci()), 0)
        return BookStatus.BOOK if games >= self._min_games else BookStatus.OUT_OF_BOOK


@dataclass(frozen=True, eq=False)
class _Question:
    path: tuple[chess.Move, ...]
    found: Callable[[BookStatus], None]


class LatestBookLookup:
    """The book status of the last move of the latest path asked about, without a wait.

    A path that the explorer's cache can answer is answered at once. Otherwise a
    thread of its own asks the masters database, and a later question takes the
    place of an earlier one, which then gets no answer. Safe to share between
    threads; `close` ends the lookup.
    """

    def __init__(self, book: OpeningBook) -> None:
        self._book = book
        # Guards everything below and wakes the thread.
        self._changed = threading.Condition()
        # The latest question, while it has no answer.
        self._question: _Question | None = None
        self._thread: threading.Thread | None = None
        self._closed = False

    def ask(self, path: Sequence[chess.Move], found: Callable[[BookStatus], None]) -> None:
        """Call `found` once with the status of the last move of `path`, which has one.

        `found` is called from this call or later from the lookup's thread.
        """
        cached = self._book.cached_statuses(path)
        with self._changed:
            if self._closed:
                return
            self._question = None if cached is not None else _Question(tuple(path), found)
            if self._question is not None:
                if self._thread is None:
                    self._thread = threading.Thread(
                        target=self._work, name=_THREAD_NAME, daemon=True
                    )
                    self._thread.start()
                self._changed.notify_all()
        if cached is not None:
            found(cached[-1])

    def close(self) -> None:
        """Answer no more questions.

        The thread is not waited for: a request that it has sent, or the pause before
        one, can take long.
        """
        with self._changed:
            self._closed = True
            self._question = None
            self._changed.notify_all()

    def _work(self) -> None:
        while True:
            with self._changed:
                self._changed.wait_for(lambda: self._closed or self._question is not None)
                if self._closed:
                    return
                question = self._question
            try:
                statuses = self._book.statuses_while(
                    question.path, lambda: self._question is question
                )
            except Exception:
                if self._closed:
                    # The explorer was closed in the middle of the question.
                    return
                # The thread has to survive for the next question.
                _log.exception("Nie udało się sprawdzić teorii")
                statuses = (BookStatus.UNKNOWN,)
            with self._changed:
                # A later question, or the end of the lookup, has taken its place.
                if self._question is not question:
                    continue
                self._question = None
            question.found(statuses[-1])

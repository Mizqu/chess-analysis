"""Judge the move that leads to the position of a live analysis (specification 4.5).

A move can be judged once the analyses of the positions before and after it are
`classification.min_depth` deep and the opening book has answered. A move whose
category depends on how good the second best one is also waits for the analysis of
the position before it with two lines (position games specification 4.8.4). It is
judged again as the analysis of the position after it deepens. The masters
database is asked apart from the analysis, which never waits for it.
"""

from collections.abc import Callable
from dataclasses import dataclass

import chess

from chess_analysis.config import ClassificationConfig
from chess_analysis.engine import Analysis
from chess_analysis.live_analysis import LiveState
from chess_analysis.move_classification import (
    Classification,
    classify_move,
    needs_second_line,
)
from chess_analysis.opening_book import BookStatus, LatestBookLookup, OpeningBook


@dataclass(frozen=True)
class Verdict:
    """What can be said about a move at one moment of the analysis."""

    # None while the move cannot be judged.
    classification: Classification | None = None
    # Whether the analyses before and after the move are there and the answer of the
    # opening book is not.
    awaits_book: bool = False


class JudgedMove:
    """The last move of a board, with what is known about it apart from the engine.

    The `Comparison` of the live analysis of that board.
    """

    def __init__(self, board: chess.Board, settings: ClassificationConfig) -> None:
        # The number of the move among those of the board, from 1.
        self.ply = len(board.move_stack)
        self._before = board.copy()
        self._move = self._before.pop()
        self._ends_the_game = not any(board.legal_moves)
        self._settings = settings
        self.depth = settings.min_depth
        # Set once, from whichever thread learns it.
        self._book: BookStatus | None = None
        self._listeners: list[Callable[[], None]] = []

    def take_book_status(self, status: BookStatus) -> None:
        self._book = status
        for listener in tuple(self._listeners):
            listener()

    def subscribe(self, listener: Callable[[], None]) -> None:
        """Call `listener` when the opening book answers after this call."""
        self._listeners.append(listener)

    def needs_second_line(self, state: LiveState) -> bool | None:
        """Whether the category depends on the analysis with two lines of the position
        before the move, as the analyses of `state` show it; None while that also
        depends on the answer of the opening book.
        """
        analyses = self._analyses(state)
        if analyses is None:
            return False
        book = self._book
        needed = needs_second_line(
            self._before,
            self._move,
            *analyses,
            self._settings,
            # Until the answer comes, the move may turn out to be out of the book.
            book=BookStatus.OUT_OF_BOOK if book is None else book,
        )
        return None if needed and book is None else needed

    def verdict(self, state: LiveState) -> Verdict:
        """Judge the move by the analyses of `state`, a search of the board after it."""
        # Read once, so that both fields of the verdict follow from the same answer.
        book = self._book
        analyses = self._analyses(state)
        if analyses is None:
            return Verdict()
        if book is None:
            return Verdict(awaits_book=True)
        two_lines = state.previous_two_lines
        # A search that is over gets no second line any more: the move is then judged
        # without it (position games specification 4.8.3).
        if two_lines is None and state.ending is None and self.needs_second_line(state):
            return Verdict()
        earlier = None if state.two_back is None else Analysis(state.two_back.lines)
        return Verdict(
            classify_move(
                self._before,
                self._move,
                *analyses,
                self._settings,
                book=book,
                earlier=earlier,
                two_lines=None if two_lines is None else Analysis(two_lines.lines),
            )
        )

    def _analyses(self, state: LiveState) -> tuple[Analysis, Analysis] | None:
        """The analyses before and after the move, once both are deep enough."""
        if state.previous is None:
            return None
        if self._ends_the_game:
            after = Analysis(())
        elif state.deepest is not None and state.deepest.depth >= self._settings.min_depth:
            after = Analysis(state.deepest.lines)
        else:
            return None
        return Analysis(state.previous.lines), after


class LiveClassification:
    """Safe to share between threads. `close` ends the questions to the opening book."""

    def __init__(self, book: OpeningBook, settings: ClassificationConfig) -> None:
        self._book = LatestBookLookup(book)
        self._settings = settings

    def follow(self, board: chess.Board, notify: Callable[[], None]) -> JudgedMove | None:
        """The last move of `board`, to be judged; None when no move led to the board.

        `notify` is called when the opening book has answered, from this call or later
        from another thread. Once another board is followed, the answer about this one
        may never come.
        """
        if not board.move_stack:
            return None
        judged = JudgedMove(board, self._settings)

        def answered(status: BookStatus) -> None:
            judged.take_book_status(status)
            notify()

        # A book move follows book moves from the initial position, and a board that
        # starts elsewhere does not tell which moves led there.
        if board.root().epd() == chess.Board().epd():
            self._book.ask(board.move_stack, answered)
        else:
            answered(BookStatus.UNKNOWN)
        return judged

    def close(self) -> None:
        self._book.close()

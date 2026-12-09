"""Analyse one collected game (games specification 4.9).

The engine analyses every position of the game once, with one line, and the
position before a move whose category can depend on it also with two lines
(position games specification 4.8.4), as deep, in its disk cache and after every
other analysis that waits. The categories of the moves of both sides follow from
those analyses and the opening book, and a game of a configured opening gets the
key of its variant. While a build holds deferrable analyses back, the explorer is
not asked either.

The engine searches as many positions of the game at once as it has processes; the
result does not depend on how many, nor on which search ends first.

The one-line analyses of the positions can also be made on their own, ahead of the
analysis of the game, which then finds them in the engine's cache.

A ready analysis whose categories earlier rules gave (position games
specification 4.9), or that is shallower than `games.analysis_depth` (game accuracy
specification 4.3), is made anew in the same way. It is then as deep as configured,
or as deep as it was where that is more, and never knows less of the theory than
before.
"""

import concurrent.futures
import logging
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from types import TracebackType

import chess

from chess_analysis.config import ClassificationConfig, Opening, RepertoireConfig
from chess_analysis.engine import Abandonment, Analysis, Engine
from chess_analysis.explorer import Explorer, ExplorerError, PositionStatistics
from chess_analysis.game_analysis.game_moves import GameRecord, read_game
from chess_analysis.game_collection.analyses import (
    AnalysedMove,
    GameAnalysis,
    PositionEvaluation,
)
from chess_analysis.game_collection.games import Game
from chess_analysis.move_classification import (
    CATEGORIES_VERSION,
    classify_move,
    needs_second_line,
)
from chess_analysis.opening_book import BookStatus, OpeningBook
from chess_analysis.repertoire.variants import game_variant_key

_LINES = 1
# For the moves whose category depends on how good the second best move is.
_SECOND_LINES = 2

# Receives how many positions are analysed, of how many.
Report = Callable[[int, int], None]

_log = logging.getLogger(__name__)


class TheoryUnavailable(Exception):
    """The theory of some move could not be told, so a recalculation would lose
    some; the message is written for the user.
    """


@dataclass(frozen=True)
class AnalysedGame:
    analysis: GameAnalysis
    # None for a game of no opening, and when the explorer could not name its positions.
    variant_key: str | None = None


class _ExplorerBetweenBuilds:
    """The explorer, asked only while no work holds deferrable analyses back."""

    def __init__(self, explorer: Explorer, engine: Engine, abandonment: Abandonment) -> None:
        self._explorer = explorer
        self._engine = engine
        self._abandonment = abandonment

    def statistics(self, board: chess.Board) -> PositionStatistics:
        self._engine.wait_while_holding_back(self._abandonment)
        return self._explorer.statistics(board)

    def master_statistics(self, board: chess.Board) -> PositionStatistics:
        self._engine.wait_while_holding_back(self._abandonment)
        return self._explorer.master_statistics(board)


class _Searches:
    """The analyses of one game, up to `workers` of them at the same time.

    `start` asks for an analysis and returns what gives its result. With one worker
    nothing runs before its result is asked for, so the engine is asked in that
    order. Leaving the block with an error abandons what still runs.
    """

    def __init__(
        self, engine: Engine, depth: int, abandonment: Abandonment, workers: int
    ) -> None:
        self._engine = engine
        self._depth = depth
        self._abandonment = abandonment.derive()
        self._pool = (
            concurrent.futures.ThreadPoolExecutor(max_workers=workers) if workers > 1 else None
        )

    def start(self, board: chess.Board, lines: int) -> Callable[[], Analysis]:
        def search() -> Analysis:
            return self._engine.analyse(
                board, self._depth, lines, self._abandonment, deferrable=True
            )

        if self._pool is None:
            return search
        return self._pool.submit(search).result

    def __enter__(self) -> "_Searches":
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if error is not None:
            self._abandonment.abandon()
        if self._pool is not None:
            self._pool.shutdown(wait=True, cancel_futures=True)


def _positions(moves: Sequence[chess.Move]) -> list[chess.Board]:
    """The position before every move from the initial one, and the one after the last."""
    boards = [chess.Board()]
    for move in moves:
        boards.append(boards[-1].copy())
        boards[-1].push(move)
    return boards


def _first_lines(
    searches: _Searches, boards: Sequence[chess.Board], workers: int
) -> Iterator[Analysis]:
    """The analysis of each of `boards` with one line, in their order.

    Up to `workers` of them are under way from the one that is waited for.
    """
    started: list[Callable[[], Analysis]] = []
    for index in range(len(boards)):
        while len(started) < min(index + workers, len(boards)):
            started.append(searches.start(boards[len(started)], _LINES))
        yield started[index]()


class GameAnalyser:
    """`depth` is that of the engine's analysis of every position of a game analysed
    for the first time or again, and the least of a recalculation.
    """

    def __init__(
        self,
        engine: Engine,
        explorer: Explorer,
        openings: Sequence[Opening],
        classification: ClassificationConfig,
        repertoire: RepertoireConfig,
        *,
        depth: int,
    ) -> None:
        self._engine = engine
        self._explorer = explorer
        self._openings = {opening.id: opening for opening in openings}
        self._classification = classification
        self._repertoire = repertoire
        self._depth = depth

    @property
    def depth(self) -> int:
        """How deep a game is analysed now; a shallower analysis is to be made anew."""
        return self._depth

    @property
    def split_move(self) -> int:
        """The move up to which the positions of a game give the key of its variant."""
        return self._repertoire.split_move

    def analyse(self, game: Game, abandonment: Abandonment, report: Report) -> AnalysedGame:
        """The analysis of `game`, and the key of its variant when it has an opening.

        Raises `UnreadableGame`, `AnalysisAbandoned`, `EngineError`, and `OSError`
        when the engine's cache cannot be written. Blocks while other work uses the
        engine or the explorer.
        """
        record = read_game(game.pgn)
        if record.too_short_to_analyse:
            return AnalysedGame(GameAnalysis(state="skipped"))
        record.require_complete()
        explorer = _ExplorerBetweenBuilds(self._explorer, self._engine, abandonment)
        analysis = self._analyse_moves(
            record, explorer, abandonment, report, depth=self._depth
        )
        return AnalysedGame(analysis, self._variant_key(game, record, explorer))

    def analyse_positions(
        self, moves: Sequence[chess.Move], abandonment: Abandonment
    ) -> None:
        """Put in the engine's cache the one-line analysis of every position of `moves`,
        played from the initial one, where `analyse` of a game with these moves finds it.

        Raises `AnalysisAbandoned`, `EngineError`, and `OSError` when the cache cannot
        be written. Blocks while other work uses the engine.
        """
        workers = self._engine.processes
        with _Searches(self._engine, self._depth, abandonment, workers) as searches:
            for _ in _first_lines(searches, _positions(moves), workers):
                pass

    def recalculate(self, game: Game, abandonment: Abandonment) -> GameAnalysis:
        """The ready analysis of `game` made anew, as deep as `depth` or, where it
        is deeper already, as deep as it is.

        Raises `TheoryUnavailable`, before the engine is asked, when the theory of
        some move cannot be told although the analysis has that of every move.
        Otherwise raises and blocks as `analyse` does.
        """
        stored = game.analysis
        record = read_game(game.pgn)
        record.require_complete()
        explorer = _ExplorerBetweenBuilds(self._explorer, self._engine, abandonment)
        return self._analyse_moves(
            record,
            explorer,
            abandonment,
            # The game stays ready, so nobody follows how far this is.
            lambda done, total: None,
            depth=max(stored.depth, self._depth),
            require_theory=not stored.book_unknown,
        )

    def variant_key(self, game: Game, abandonment: Abandonment) -> str | None:
        """The key of the variant of `game`, found without analysing it.

        None for a game of no opening, and when the explorer cannot name its
        positions. Raises `UnreadableGame`, `AnalysisAbandoned`, and `EngineError`
        when the engine is closed. Blocks while a build holds deferrable analyses
        back.
        """
        explorer = _ExplorerBetweenBuilds(self._explorer, self._engine, abandonment)
        return self._variant_key(game, read_game(game.pgn), explorer)

    def _analyse_moves(
        self,
        record: GameRecord,
        explorer: _ExplorerBetweenBuilds,
        abandonment: Abandonment,
        report: Report,
        *,
        depth: int,
        require_theory: bool = False,
    ) -> GameAnalysis:
        """The analysis of every position, from the initial one to the last, and the
        category of every move.
        """
        book = OpeningBook(explorer, self._classification.book_min_games)
        # Before the engine: which moves need a second line depends on the theory.
        statuses = book.statuses([played.move for played in record.moves])
        if require_theory and BookStatus.UNKNOWN in statuses:
            raise TheoryUnavailable("Baza partii mistrzów jest niedostępna.")
        total = len(record.moves) + 1
        boards = _positions([played.move for played in record.moves])
        workers = self._engine.processes
        with _Searches(self._engine, depth, abandonment, workers) as searches:
            found = _first_lines(searches, boards, workers)
            analyses = [next(found)]
            report(1, total)
            moves = []
            for index, (played, status) in enumerate(zip(record.moves, statuses, strict=True)):
                board = boards[index]
                analyses.append(next(found))
                before, after = analyses[index], analyses[index + 1]
                two_lines = None
                if needs_second_line(
                    board, played.move, before, after, self._classification, book=status
                ):
                    two_lines = searches.start(board, _SECOND_LINES)()
                judged = classify_move(
                    board,
                    played.move,
                    before,
                    after,
                    self._classification,
                    book=status,
                    earlier=analyses[index - 1] if index else None,
                    two_lines=two_lines,
                )
                moves.append(
                    AnalysedMove(
                        uci=played.move.uci(),
                        category=judged.category,
                        loss=judged.loss,
                        clock=played.clock,
                    )
                )
                report(len(analyses), total)
        return GameAnalysis(
            state="ready",
            depth=depth,
            categories_version=CATEGORIES_VERSION,
            moves=tuple(moves),
            positions=tuple(_evaluation(analysis) for analysis in analyses),
            book_unknown=BookStatus.UNKNOWN in statuses,
        )

    def _variant_key(
        self, game: Game, record: GameRecord, explorer: _ExplorerBetweenBuilds
    ) -> str | None:
        opening = self._openings.get(game.opening_id)
        if opening is None:
            return None
        moves = [played.move for played in record.moves]
        try:
            return game_variant_key(opening, moves, self._repertoire, explorer.statistics)
        except ExplorerError as error:
            _log.warning("Nie ustalono wariantu partii %s: %s", game.uuid, error)
            return None


def _evaluation(analysis: Analysis) -> PositionEvaluation:
    # No line where the game ends by mate or stalemate.
    if not analysis.lines:
        return PositionEvaluation(cp=None, mate=None, best=None)
    line = analysis.lines[0]
    score = line.score.white()
    return PositionEvaluation(cp=score.score(), mate=score.mate(), best=line.move.uci())

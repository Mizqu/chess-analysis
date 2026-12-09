"""Analyse the collected games in the background, one after another (specification 4.9).

The queue has three groups, each newest first (game accuracy specification 4.3):
the games without a stored analysis, then those whose analysis earlier rules made,
then those whose analysis is shallower than `games.analysis_depth`. A game that the
user asked to analyse again, or sent from its page, goes before them all. A game
that arrives gets its opening at once. One that is too short to analyse is stored
as skipped.

An analysis that fails is stored as failed and tried again after a restart. One
whose result cannot be stored counts as failed until then. Stopping the queue
leaves the game in analysis as it was.

A game of the last two groups is recalculated (position games specification 4.9):
it stays ready with its old analysis until the new one is stored. One that is in
both is recalculated once. A recalculation that fails, or whose result cannot be
stored, leaves the old analysis and is tried again after a restart.

While the user has paused the recalculation of the history (game accuracy
specification 4.3), neither group is queued. The game that is recalculated then is
finished; the games without an analysis, those asked for and those sent from their
page go on as before. The choice is read when the queue picks a game, and a
recalculation is not interrupted.

An analysed game whose variant the explorer could not name has it looked for once
after the next start, while the queue is empty.

A key that another `repertoire.split_move` gave is removed at the start and looked
for again before the queued games, without analysing the game. When the explorer
cannot name it then, it counts as not named, as above.
"""

import logging
import threading
import traceback
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from chess_analysis.config import Opening
from chess_analysis.engine import Abandonment, AnalysisAbandoned, EngineError
from chess_analysis.game_analysis.analyser import (
    AnalysedGame,
    GameAnalyser,
    TheoryUnavailable,
)
from chess_analysis.game_analysis.game_moves import UnreadableGame, read_game, same_moves
from chess_analysis.game_analysis.opening_assignment import assigned_opening
from chess_analysis.game_collection.analyses import GameAnalysis
from chess_analysis.game_collection.events import AnalysisProgress, GameFeed
from chess_analysis.game_collection.games import Game, ListedGame
from chess_analysis.game_collection.storage import GameStore
from chess_analysis.repertoire.storage import DataFileError

_THREAD_NAME = "game-analysis"
# How long a stop waits for a request to the explorer that is under way.
_STOP_TIMEOUT_SECONDS = 5
# The wait after the queue itself failed, so that it does not fail again at once.
_RETRY_SECONDS = 30
# The changes that leave a game without the key of its variant.
_NO_VARIANT = {"variant_key": None, "variant_split_move": None}

_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class _Running:
    """The game that the queue works on."""

    uuid: str
    abandonment: Abandonment
    # Of a ready analysis, so the game stays ready meanwhile.
    recalculation: bool


class AnalysisQueue:
    """Safe to share between threads.

    `start` begins the work and `close` ends it. Close the queue before its engine
    and explorer. `recalculates_history` says whether the games of the last two groups
    are queued; it is asked when the queue picks a game, with the lock held.
    """

    def __init__(
        self,
        store: GameStore,
        feed: GameFeed,
        analyser: GameAnalyser,
        openings: Sequence[Opening],
        recalculates_history: Callable[[], bool],
    ) -> None:
        self._store = store
        self._feed = feed
        self._analyser = analyser
        self._openings = openings
        self._recalculates_history = recalculates_history
        # Games whose key the start removed, because another split move gave it.
        self._outdated: list[Game] = []
        # The other analysed games of an opening that lacked their key at the start.
        self._unnamed: list[Game] = []
        # Ends the wait for a build before the search for such a key.
        self._naming = Abandonment()
        # Guards the four fields below, and the choice of the next game.
        self._lock = threading.RLock()
        # The game in analysis or recalculation.
        self._running: _Running | None = None
        # The games that the user asked to analyse again, in the order of asking.
        self._requested: list[str] = []
        # Why the result of a game could not be stored.
        self._unsaved: dict[str, str] = {}
        # The games whose recalculation failed: they keep their analysis until a restart.
        self._kept: set[str] = set()
        self._wake = threading.Event()
        self._stopping = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        # A daemon, so that a request without an answer does not keep the application open.
        self._thread = threading.Thread(target=self._work, name=_THREAD_NAME, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._stopping.set()
        self._naming.abandon()
        with self._lock:
            if self._running is not None:
                self._running.abandonment.abandon()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(_STOP_TIMEOUT_SECONDS)

    def wake(self) -> None:
        """Look for games to analyse: new ones are in the store."""
        self._wake.set()

    def prepared(self, game: Game) -> Game:
        """`game` with the opening that it belongs to now, and skipped when too short.

        A game that moves to an opening loses its analysis, so that the next one
        finds the key of its variant.
        """
        record = read_game(game.pgn)
        changes: dict[str, object] = {}
        opening_id = assigned_opening(
            self._openings, game.color, [played.move for played in record.moves]
        )
        if opening_id != game.opening_id:
            changes = {"opening_id": opening_id, **_NO_VARIANT}
            if opening_id is not None:
                changes["analysis"] = None
        if record.too_short_to_analyse:
            changes["analysis"] = GameAnalysis(state="skipped")
        return game.model_copy(update=changes)

    def listed(self, game: Game) -> ListedGame:
        """The entry of the list of a stored game, as far as its analysis is now."""
        entry = game.summary()
        if game.analysis is not None:
            return entry
        with self._lock:
            running = self._running_on(game.uuid)
            # A recalculation that still ends after the analysis was removed is not one.
            if running is not None and not running.recalculation:
                return entry.model_copy(update={"analysis_state": "running"})
            if game.uuid in self._unsaved:
                return entry.model_copy(update={"analysis_state": "failed"})
        return entry

    def problem(self, uuid: str) -> str | None:
        """Why the result of the game's analysis could not be stored, if it could not."""
        with self._lock:
            return self._unsaved.get(uuid)

    def reanalyse(self, uuid: str) -> ListedGame | None:
        """Analyse the game again, before the queued ones; None for an unknown game.

        The stored analysis is removed, also while it is recalculated, which ends
        then. A game in analysis, and one too short to analyse, stays as it is.
        Raises `DataFileError`.
        """
        game = self._store.game(uuid)
        if game is None:
            return None
        with self._lock:
            running = self._running_on(uuid)
            if running is not None and not running.recalculation:
                return self.listed(game)
            changed = self._store.change(game, _without_result)
            if changed is None:
                return None
            if changed.analysis is None:
                if running is not None:
                    running.abandonment.abandon()
                self._unsaved.pop(uuid, None)
                if uuid not in self._requested:
                    self._requested.append(uuid)
            # Held back from the queue until it is told, so that "running" comes after.
            self._publish(self.listed(changed))
        self._wake.set()
        return self.listed(changed)

    def history_waiting(self) -> int:
        """How many games wait for a recalculation, whether or not it is paused."""
        with self._lock:
            kept = set(self._kept)
        return sum(
            1
            for game in self._store.games()
            if game.analysis is not None and self._outdated_analysis(game, kept)
        )

    def analyse_first(self, uuid: str) -> None:
        """Analyse the stored game before the queued ones, as after `reanalyse`.

        The game in analysis is not interrupted. A game that is not queued stays as it is.
        """
        with self._lock:
            if uuid not in self._requested:
                self._requested.append(uuid)
        self._wake.set()

    def _work(self) -> None:
        self._guarded(self._restore)
        while not self._stopping.is_set():
            # Cleared first, so that a game that arrives during the choice is not missed.
            self._wake.clear()
            if not (
                # Before the analyses: the catalog misses these games until they have a key.
                self._guarded(lambda: self._name_next(self._outdated))
                or self._guarded(self._analyse_next)
                or self._guarded(lambda: self._name_next(self._unnamed))
            ):
                self._wake.wait()

    def _guarded(self, work) -> bool:
        """Do `work`; a failure is logged and leaves the queue going."""
        try:
            return bool(work())
        except Exception as error:
            _log_failure("Kolejka analizy partii nie powiodła się", error)
            self._stopping.wait(_RETRY_SECONDS)
            return True

    def _restore(self) -> None:
        """Bring the stored games up to date and queue the failed ones again."""
        outdated: set[str] = set()

        def restored(game: Game) -> Game:
            if (
                game.variant_key is not None
                and game.variant_split_move != self._analyser.split_move
            ):
                outdated.add(game.uuid)
                game = game.model_copy(update=_NO_VARIANT)
            if game.analysis is not None and game.analysis.state == "failed":
                game = game.model_copy(update={"analysis": None})
            return self.prepared(game)

        self._store.change_all(restored)
        unnamed = [
            game
            for game in self._store.games()
            if game.opening_id is not None and game.variant_key is None
        ]
        # Whatever the state of their analysis: they had a key.
        self._outdated = [game for game in unnamed if game.uuid in outdated]
        self._unnamed = [
            game
            for game in unnamed
            if game.uuid not in outdated
            and game.analysis is not None
            and game.analysis.state == "ready"
        ]

    def _analyse_next(self) -> bool:
        """Analyse or recalculate the next game of the queue; False when there is none."""
        with self._lock:
            if self._stopping.is_set() or (game := self._next_game()) is None:
                return False
            running = _Running(
                game.uuid, Abandonment(), recalculation=game.analysis is not None
            )
            self._running = running
        stored = None
        try:
            if running.recalculation:
                self._recalculate(game, running.abandonment)
            else:
                stored = self._analyse(game, running.abandonment)
        finally:
            with self._lock:
                self._running = None
        # A recalculation tells of its end itself.
        if not running.recalculation and not self._stopping.is_set():
            self._publish(self.listed(stored or game))
        return True

    def _name_next(self, games: list[Game]) -> bool:
        """Look for the key of the first of `games` and take it off; False when none is left."""
        if self._stopping.is_set() or not games:
            return False
        game = games.pop(0)
        try:
            key = self._analyser.variant_key(game, self._naming)
        except AnalysisAbandoned:
            return False
        except (UnreadableGame, EngineError) as error:
            _log.warning("Nie ustalono wariantu partii %s: %s", game.uuid, error)
            return True

        def named(stored: Game) -> Game:
            # An analysis that ran in the meantime has the newer key.
            if (
                stored.variant_key is not None
                or stored.opening_id != game.opening_id
                or not same_moves(stored.pgn, game.pgn)
            ):
                return stored
            return stored.model_copy(update=self._variant(key))

        if key is not None:
            try:
                self._store.change(game, named)
            except DataFileError as error:
                _log.warning("%s", error)
        return True

    def _next_game(self) -> Game | None:
        """Take the lock first."""
        recalculating = self._recalculates_history()
        waiting = {
            game.uuid: game
            # Newest first.
            for game in self._store.games()
            if self._waits(game, recalculating=recalculating)
        }
        self._requested = [uuid for uuid in self._requested if uuid in waiting]
        if self._requested:
            return waiting[self._requested[0]]
        # The first of the earliest group, so its newest.
        return min(waiting.values(), key=_group, default=None)

    def _waits(self, game: Game, *, recalculating: bool) -> bool:
        """Whether `game` is in the queue; a recalculation only when `recalculating`."""
        if game.analysis is None:
            return game.uuid not in self._unsaved
        return recalculating and self._outdated_analysis(game, self._kept)

    def _outdated_analysis(self, game: Game, kept: set[str]) -> bool:
        """Whether the analysis of `game` waits for a recalculation: not one that `kept` holds."""
        analysis = game.analysis
        outdated = analysis.of_earlier_rules or analysis.shallower_than(self._analyser.depth)
        return outdated and game.uuid not in kept

    def _running_on(self, uuid: str) -> _Running | None:
        """What the queue works on, when that is the game `uuid`. Take the lock first."""
        running = self._running
        return running if running is not None and running.uuid == uuid else None

    def _recalculate(self, game: Game, abandonment: Abandonment) -> None:
        """Replace the analysis of `game` with one by the rules and depth of now."""
        try:
            analysis = self._analyser.recalculate(game, abandonment)
            with self._lock:
                # Not when the queue stops or a new analysis was asked for meanwhile.
                abandonment.check()
                stored = self._store.change(
                    game,
                    lambda stored: (
                        stored.model_copy(update={"analysis": analysis})
                        if same_moves(stored.pgn, game.pgn)
                        else stored
                    ),
                )
                if stored is not None:
                    self._publish(self.listed(stored))
            return
        except AnalysisAbandoned:
            return
        except (UnreadableGame, EngineError, TheoryUnavailable, DataFileError) as error:
            problem = str(error)
        except OSError as error:
            problem = f"Nie można zapisać danych aplikacji: {error}"
        except Exception as error:
            _log_failure(f"Przeliczenie analizy partii {game.uuid} nie powiodło się", error)
            problem = f"błąd programu ({type(error).__name__})"
        # The engine fails when the application closes it, which is no failure of the game.
        if self._stopping.is_set():
            return
        _log.warning("Partia %s zachowuje wcześniejszą analizę: %s", game.uuid, problem)
        with self._lock:
            self._kept.add(game.uuid)

    def _analyse(self, game: Game, abandonment: Abandonment) -> Game | None:
        """Analyse `game` and store the result; None when nothing was stored."""

        def report(done: int, total: int) -> None:
            self._publish(
                self._running_entry(game), analysed_positions=done, total_positions=total
            )

        try:
            report(0, len(read_game(game.pgn).moves) + 1)
            result = self._analyser.analyse(game, abandonment, report)
        except AnalysisAbandoned:
            return None
        except (UnreadableGame, EngineError) as error:
            result = _failed(str(error))
        except OSError as error:
            result = _failed(f"Nie można zapisać danych aplikacji: {error}")
        except Exception as error:
            _log_failure(f"Analiza partii {game.uuid} nie powiodła się", error)
            result = _failed(
                f"Analiza nie powiodła się z powodu błędu programu ({type(error).__name__}). "
                "Szczegóły są w logu."
            )
        # The engine fails when the application closes it, which is no failure of the game.
        if self._stopping.is_set():
            return None
        if result.analysis.state == "failed":
            _log.warning(
                "Nie przeanalizowano partii %s: %s", game.uuid, result.analysis.problem
            )

        def completed(stored: Game) -> Game:
            # The archive may have replaced the game with one of other moves meanwhile.
            if not same_moves(stored.pgn, game.pgn):
                return stored
            changes: dict[str, object] = {"analysis": result.analysis}
            # A key that could not be found now does not remove the known one.
            if result.variant_key is not None:
                changes.update(self._variant(result.variant_key))
            return stored.model_copy(update=changes)

        try:
            return self._store.change(game, completed)
        except DataFileError as error:
            _log.warning("%s", error)
            with self._lock:
                self._unsaved[game.uuid] = str(error)
            return None

    def _variant(self, key: str) -> dict[str, object]:
        """The changes that give a game the key found now."""
        return {"variant_key": key, "variant_split_move": self._analyser.split_move}

    def _running_entry(self, game: Game) -> ListedGame:
        return game.summary().model_copy(update={"analysis_state": "running"})

    def _publish(self, entry: ListedGame, **progress: int) -> None:
        fields = {
            "uuid", "analysis_state", "error_counts", "accuracy", "chess_com_accuracy"
        }
        event = AnalysisProgress(**entry.model_dump(include=fields), **progress)
        self._feed.publish("analysis_progress", event.model_dump(mode="json"))


def _group(game: Game) -> int:
    """The place of a waiting game's group in the queue: the lower, the sooner."""
    if game.analysis is None:
        return 0
    return 1 if game.analysis.of_earlier_rules else 2


def _without_result(game: Game) -> Game:
    """`game` ready to be analysed again; a skipped game has no result to remove."""
    if game.analysis is not None and game.analysis.state == "skipped":
        return game
    return game.model_copy(update={"analysis": None})


def _failed(problem: str) -> AnalysedGame:
    return AnalysedGame(GameAnalysis(state="failed", problem=problem))


def _log_failure(what: str, error: Exception) -> None:
    # Without the message, which could repeat the record of a game with its players.
    _log.error(
        "%s (%s)\n%s",
        what,
        type(error).__name__,
        "".join(traceback.format_tb(error.__traceback__)),
    )

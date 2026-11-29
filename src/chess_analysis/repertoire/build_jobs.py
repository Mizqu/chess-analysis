"""Build repertoires in the background, one at a time.

A build that fails leaves the stored repertoire as it was.
"""

import logging
import threading
from collections.abc import Callable, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict

from chess_analysis.config import Opening, RepertoireConfig
from chess_analysis.engine import Engine, EngineError
from chess_analysis.explorer import Explorer, ExplorerError
from chess_analysis.repertoire.building import BuildProgress, build_repertoire
from chess_analysis.repertoire.storage import DataFileError, RepertoireStore
from chess_analysis.repertoire.variants import PlayedGame

_log = logging.getLogger(__name__)


class BuildInProgress(Exception):
    """Another build runs; the message is written for the user."""


class BuildState(BaseModel):
    """The latest build of an opening since the application started."""

    model_config = ConfigDict(frozen=True)

    opening_id: str
    status: Literal["running", "done", "failed"]
    progress: BuildProgress
    # Why the build failed, written for the user.
    error: str | None


class BuildJobs:
    """Safe to share between threads.

    `own_games` gives the user's games of an opening, by its id; a variant that at
    least `min_own_games` of them took joins the repertoire.
    """

    def __init__(
        self,
        settings: RepertoireConfig,
        depth: int,
        explorer: Explorer,
        engine: Engine,
        store: RepertoireStore,
        own_games: Callable[[str], Sequence[PlayedGame]],
        min_own_games: int,
    ) -> None:
        self._settings = settings
        self._depth = depth
        self._explorer = explorer
        self._engine = engine
        self._store = store
        self._own_games = own_games
        self._min_own_games = min_own_games
        self._lock = threading.Lock()
        self._running: Opening | None = None
        self._states: dict[str, BuildState] = {}

    def state(self, opening_id: str) -> BuildState | None:
        with self._lock:
            return self._states.get(opening_id)

    def start(
        self, opening: Opening, *, refresh: bool, prepare: Callable[[], None] | None = None
    ) -> BuildState:
        """Start building the repertoire of `opening`, or raise `BuildInProgress`.

        `prepare` changes what the build reads: it runs only when the build can
        start, before it, and no other build starts if it raises.
        """
        with self._lock:
            if self._running is not None:
                raise BuildInProgress(
                    f"Trwa budowanie debiutu „{self._running.name}”. "
                    "Poczekaj na jego koniec."
                )
            if prepare is not None:
                prepare()
            state = BuildState(
                opening_id=opening.id,
                status="running",
                progress=BuildProgress(stage="tree", done=0, total=100),
                error=None,
            )
            # A daemon, so that an unfinished build does not keep the application open.
            thread = threading.Thread(target=self._run, args=(opening, refresh), daemon=True)
            thread.start()
            self._running = opening
            self._states[opening.id] = state
            return state

    def _run(self, opening: Opening, refresh: bool) -> None:
        error: str | None = "Budowanie zostało przerwane."
        try:
            choices = self._store.choices(opening.id)
            # Also while the build waits for the explorer between its analyses.
            with self._engine.holding_back_deferrable():
                repertoire = build_repertoire(
                    opening,
                    self._settings,
                    depth=self._depth,
                    explorer=self._explorer,
                    engine=self._engine,
                    choices={position: choice.move for position, choice in choices.items()},
                    own_games=self._own_games(opening.id),
                    min_own_games=self._min_own_games,
                    refresh=refresh,
                    report=lambda progress: self._change(opening.id, progress=progress),
                )
            self._store.save(repertoire)
            error = None
        except (ExplorerError, EngineError, DataFileError) as failure:
            error = str(failure)
        except OSError as failure:
            error = f"Nie można zapisać danych aplikacji: {failure}"
        except Exception as failure:
            _log.exception("Budowanie debiutu %s nie powiodło się", opening.id)
            error = (
                f"Budowanie nie powiodło się z powodu błędu programu ({type(failure).__name__}). "
                "Szczegóły są w logu."
            )
        finally:
            if error is not None:
                _log.warning("Nie zbudowano repertuaru debiutu %s: %s", opening.id, error)
            self._change(
                opening.id,
                status="done" if error is None else "failed",
                error=error,
            )

    def _change(self, opening_id: str, **changes) -> None:
        with self._lock:
            self._states[opening_id] = self._states[opening_id].model_copy(update=changes)
            # Released together with the final state, so that whoever sees it can build.
            if self._states[opening_id].status != "running":
                self._running = None

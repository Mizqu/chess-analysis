"""Assemble the web application."""

import logging
import mimetypes
import os
import random
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from chess_analysis.assistant import Assistant, ClientFactory
from chess_analysis.catalog.descriptions import DescriptionStore
from chess_analysis.catalog.variant_games import played_games
from chess_analysis.chess_com import ChessCom
from chess_analysis.config import Config
from chess_analysis.engine import Engine
from chess_analysis.explorer import TOKEN_VARIABLE, Explorer
from chess_analysis.game_analysis.analyser import GameAnalyser
from chess_analysis.game_analysis.analysis_queue import AnalysisQueue
from chess_analysis.game_analysis.position_preparation import PositionPreparation
from chess_analysis.game_collection.events import GameFeed
from chess_analysis.game_collection.game_in_progress import GameInProgress
from chess_analysis.game_collection.game_page_import import GamePageImport
from chess_analysis.game_collection.storage import GameStore
from chess_analysis.game_collection.synchronization import Synchronization
from chess_analysis.live_analysis import LiveAnalysis
from chess_analysis.live_classification import LiveClassification
from chess_analysis.opening_book import OpeningBook
from chess_analysis.position_search import PositionSearch
from chess_analysis.practice.progress import ProgressStore
from chess_analysis.practice.sessions import PracticeSessions
from chess_analysis.repertoire.build_jobs import BuildJobs
from chess_analysis.repertoire.explanations import ExplanationStore
from chess_analysis.repertoire.storage import DataFileError, RepertoireStore
from chess_analysis.saved_lines import SavedLineStore
from chess_analysis.settings import (
    EngineSettings,
    HistoryReanalysisSettings,
    PositionSearchSettings,
    SettingsStore,
)
from chess_analysis.web.analysis import analysis_router
from chess_analysis.web.builds import builds_router
from chess_analysis.web.catalog import catalog_router
from chess_analysis.web.chat import chat_router
from chess_analysis.web.explanations import explanations_router
from chess_analysis.web.games import games_router
from chess_analysis.web.local_only import LocalOnlyMiddleware
from chess_analysis.web.openings import openings_router
from chess_analysis.web.pgn import pgn_router
from chess_analysis.web.position_games import position_games_router
from chess_analysis.web.positions import positions_router
from chess_analysis.web.practice import practice_router
from chess_analysis.web.saved_lines import saved_lines_router
from chess_analysis.web.settings import settings_router

_STATIC_DIR = Path(__file__).parent / "static"

_log = logging.getLogger(__name__)

# The Windows registry can map these extensions to types that make a browser
# refuse ES modules and style sheets.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")


def create_app(
    config: Config,
    *,
    explorer_transport: httpx.BaseTransport | None = None,
    claude_client: ClientFactory | None = None,
    chess_com_transport: httpx.BaseTransport | None = None,
    monotonic: Callable[[], float] = time.monotonic,
) -> FastAPI:
    """Build the application.

    `explorer_transport` and `chess_com_transport` replace the network behind the
    explorer and chess.com, `claude_client` the client that talks to Claude Code, and
    `monotonic` the clock by which a game in progress is abandoned.
    Raises `DataFileError` when a data file has a schema version that the application
    does not know.
    """
    descriptions = DescriptionStore(config.data_dir)
    games = GameStore(config.data_dir)
    game_feed = GameFeed()
    chess_com = ChessCom(config.chess_com, transport=chess_com_transport)
    explorer = Explorer(
        config.explorer,
        config.data_dir,
        os.environ.get(TOKEN_VARIABLE),
        transport=explorer_transport,
    )
    engine = Engine(config.engine, config.data_dir)
    # A process of its own, so that no other analysis makes the shown position wait.
    live_analysis = LiveAnalysis(config.engine)
    live_classification = LiveClassification(
        OpeningBook(explorer, config.classification.book_min_games), config.classification
    )
    repertoires = RepertoireStore(config.data_dir)
    # On the background process and behind the builds, like every analysis of a game.
    analyser = GameAnalyser(
        engine,
        explorer,
        config.openings,
        config.classification,
        config.repertoire,
        depth=config.games.analysis_depth,
    )
    settings = SettingsStore(
        config.data_dir,
        engine=EngineSettings(
            lines=config.engine.analysis_lines, depth=config.engine.analysis_depth
        ),
        position_search=PositionSearchSettings(
            days=config.position_search.days, max_move=config.position_search.max_move
        ),
        history_reanalysis=HistoryReanalysisSettings(enabled=config.games.reanalyse_history),
    )

    def recalculates_history() -> bool:
        try:
            return settings.history_reanalysis().enabled
        except DataFileError as error:
            # The queue must not stop for a file that the next choice replaces.
            _log.warning("Przeliczanie historii według konfiguracji. %s", error)
            return config.games.reanalyse_history

    game_analyses = AnalysisQueue(
        games, game_feed, analyser, config.openings, recalculates_history
    )
    synchronization = Synchronization(
        config.chess_com,
        chess_com,
        games,
        game_feed,
        range_days=lambda: settings.position_search().days,
        prepare=game_analyses.prepared,
        on_new_games=game_analyses.wake,
    )
    # By the analyser of the games, so that their analysis finds what was prepared.
    preparation = PositionPreparation(analyser)
    game_in_progress = GameInProgress(
        monotonic,
        on_change=lambda game: preparation.prepare(() if game is None else game.moves),
    )
    page_import = GamePageImport(
        config.chess_com.username,
        chess_com,
        games,
        synchronization,
        analyse_first=game_analyses.analyse_first,
        game_over=game_in_progress.end,
    )
    position_search = PositionSearch(
        games,
        settings,
        now=lambda: datetime.now(UTC),
        incomplete_months=synchronization.incomplete_months,
    )
    # The same engine and explorer as the other routes: one analysis and one request at a time.
    builds = BuildJobs(
        config.repertoire,
        config.engine.build_depth,
        explorer,
        engine,
        repertoires,
        own_games=lambda opening_id: played_games(
            games.games(), opening_id, config.repertoire.split_move
        ),
        min_own_games=config.catalog.min_own_games,
    )
    explanations = ExplanationStore(config.data_dir)
    # The chats can search the user's games; the explainer and the describer cannot.
    chat = Assistant(
        config,
        engine,
        explorer,
        create_client=claude_client,
        keep_conversation=True,
        position_search=position_search,
    )
    # Apart from the chat, so that nothing of a game gets into the study of the openings.
    game_chat = Assistant(
        config,
        engine,
        explorer,
        create_client=claude_client,
        keep_conversation=True,
        position_search=position_search,
    )
    # Apart from both, and with no reviewed game to tell of.
    catalog_chat = Assistant(
        config,
        engine,
        explorer,
        create_client=claude_client,
        keep_conversation=True,
        position_search=position_search,
        offers_game_context=False,
    )
    # Apart from the chat, so that an explanation depends on its variant alone.
    explainer = Assistant(
        config, engine, explorer, create_client=claude_client, keep_conversation=False
    )
    describer = Assistant(
        config,
        engine,
        explorer,
        create_client=claude_client,
        keep_conversation=False,
        records_descriptions=True,
    )
    progress = ProgressStore(config.data_dir)
    practice = PracticeSessions(repertoires, progress, chance=random.Random(), today=date.today)
    saved_lines = SavedLineStore(config.data_dir, now=lambda: datetime.now(UTC))

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        # Each in a thread of its own, so that the start waits neither for the stored
        # games nor for chess.com.
        game_analyses.start()
        synchronization.start()
        try:
            yield
        finally:
            # The assistants go first: their tools use the engine and the explorer.
            try:
                await chat.close()
                await game_chat.close()
                await catalog_chat.close()
                await explainer.close()
                await describer.close()
            finally:
                game_in_progress.close()
                preparation.close()
                live_analysis.close()
                live_classification.close()
                # Before its engine and explorer, so that their end fails no game.
                game_analyses.close()
                engine.close()
                explorer.close()
                synchronization.close()
                chess_com.close()

    # The generated API documentation pages load their scripts from a CDN.
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.add_middleware(LocalOnlyMiddleware, port=config.server.port)
    app.state.game_in_progress = game_in_progress
    app.include_router(
        openings_router(config.openings, repertoires, explanations, builds, progress)
    )
    app.include_router(builds_router(config.openings, repertoires, builds))
    app.include_router(pgn_router(config.openings, repertoires, explanations))
    app.include_router(practice_router(config.openings, repertoires, practice))
    app.include_router(positions_router(explorer))
    app.include_router(saved_lines_router(config.openings, repertoires, saved_lines))
    app.include_router(
        settings_router(
            settings,
            on_search_days_change=synchronization.request_range_check,
            history_waiting=game_analyses.history_waiting,
            on_history_reanalysis_enabled=game_analyses.wake,
        )
    )
    app.include_router(position_games_router(position_search))
    app.include_router(
        analysis_router(live_analysis, live_classification, config.engine)
    )
    app.include_router(
        chat_router(
            chat,
            game_chat,
            catalog_chat,
            config.openings,
            repertoires,
            games,
            game_analyses,
            descriptions,
            config.catalog.position_move,
        )
    )
    app.include_router(
        explanations_router(config.openings, repertoires, explanations, explainer)
    )
    app.include_router(
        games_router(
            config.openings,
            games,
            synchronization,
            game_feed,
            game_analyses,
            repertoires,
            page_import,
            game_in_progress if config.engine.prepare_games_in_progress else None,
        )
    )

    app.include_router(
        catalog_router(
            config.openings,
            repertoires,
            descriptions,
            describer,
            games,
            config.catalog,
            config.repertoire.split_move,
        )
    )

    @app.get("/")
    def page() -> FileResponse:
        return FileResponse(_STATIC_DIR / "index.html")

    app.mount("/static", StaticFiles(directory=_STATIC_DIR), name="static")
    return app

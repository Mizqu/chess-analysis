"""Assemble the web application."""

import mimetypes
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from chess_analysis.config import Config
from chess_analysis.engine import Engine
from chess_analysis.explorer import TOKEN_VARIABLE, Explorer
from chess_analysis.repertoire.build_jobs import BuildJobs
from chess_analysis.repertoire.storage import RepertoireStore
from chess_analysis.web.analysis import analysis_router
from chess_analysis.web.builds import builds_router
from chess_analysis.web.local_only import LocalOnlyMiddleware
from chess_analysis.web.openings import openings_router
from chess_analysis.web.positions import positions_router

_STATIC_DIR = Path(__file__).parent / "static"

# The Windows registry can map these extensions to types that make a browser
# refuse ES modules and style sheets.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")


def create_app(config: Config, *, explorer_transport: httpx.BaseTransport | None = None) -> FastAPI:
    """Build the application. `explorer_transport` replaces the network behind the explorer."""
    explorer = Explorer(
        config.explorer,
        config.data_dir,
        os.environ.get(TOKEN_VARIABLE),
        transport=explorer_transport,
    )
    engine = Engine(config.engine, config.data_dir)
    repertoires = RepertoireStore(config.data_dir)
    # The same engine and explorer as the other routes: one analysis and one request at a time.
    builds = BuildJobs(
        config.repertoire, config.engine.build_depth, explorer, engine, repertoires
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            engine.close()
            explorer.close()

    # The generated API documentation pages load their scripts from a CDN.
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.add_middleware(LocalOnlyMiddleware, port=config.server.port)
    app.include_router(openings_router(config.openings, repertoires, builds))
    app.include_router(builds_router(config.openings, repertoires, builds))
    app.include_router(positions_router(explorer))
    app.include_router(analysis_router(engine))

    @app.get("/")
    def page() -> FileResponse:
        return FileResponse(_STATIC_DIR / "index.html")

    app.mount("/static", StaticFiles(directory=_STATIC_DIR), name="static")
    return app

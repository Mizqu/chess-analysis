"""Start the application: ``python -m chess_analysis --config config.yaml``."""

import argparse
from pathlib import Path

import uvicorn

from chess_analysis.config import ConfigError, load_config
from chess_analysis.repertoire.storage import DataFileError
from chess_analysis.web.app import create_app
from chess_analysis.web.local_only import LOOPBACK_HOST

# How long a stop waits for open requests: a stream of events stays open as long
# as what it reports on.
_SHUTDOWN_TIMEOUT_SECONDS = 3


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m chess_analysis")
    parser.add_argument("--config", required=True, type=Path, help="plik konfiguracji YAML")
    arguments = parser.parse_args(argv)
    try:
        config = load_config(arguments.config)
        app = create_app(config)
    except (ConfigError, DataFileError) as error:
        raise SystemExit(str(error)) from None
    uvicorn.run(
        app,
        host=LOOPBACK_HOST,
        port=config.server.port,
        timeout_graceful_shutdown=_SHUTDOWN_TIMEOUT_SECONDS,
    )


if __name__ == "__main__":
    main()

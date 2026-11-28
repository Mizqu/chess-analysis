"""Start the application: ``python -m chess_analysis --config config.yaml``."""

import argparse
from pathlib import Path

import uvicorn

from chess_analysis.config import ConfigError, load_config
from chess_analysis.web.app import create_app
from chess_analysis.web.local_only import LOOPBACK_HOST


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m chess_analysis")
    parser.add_argument("--config", required=True, type=Path, help="plik konfiguracji YAML")
    arguments = parser.parse_args(argv)
    try:
        config = load_config(arguments.config)
    except ConfigError as error:
        raise SystemExit(str(error)) from None
    uvicorn.run(create_app(config), host=LOOPBACK_HOST, port=config.server.port)


if __name__ == "__main__":
    main()

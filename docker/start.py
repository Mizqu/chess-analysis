"""Start the application in its container.

The user's configuration file stays as it is on the host: only the two paths that
differ in the container are replaced. The application listens on the loopback
address only, so a forwarder passes it the connections that Docker delivers to
the container's network interface.
"""

import ntpath
import os
import subprocess
import sys
from pathlib import Path, PureWindowsPath

import yaml

from chess_analysis.config import ConfigError, load_config
from chess_analysis.web.local_only import LOOPBACK_HOST

# The targets of the mounts in compose.yaml.
_USER_CONFIG = Path("/config/config.yaml")
_DATA_DIR = "/data"
# Where the Dockerfile puts Stockfish.
_ENGINE_PATH = "/usr/local/bin/stockfish"
_CONTAINER_CONFIG = Path("/tmp/config.yaml")
# The container port that compose.yaml publishes.
_FORWARDED_PORT = 8000


def main() -> None:
    try:
        settings = yaml.safe_load(_USER_CONFIG.read_text(encoding="utf-8"))
        host_data_dir = str(settings["data_dir"])
        settings["data_dir"] = _DATA_DIR
        settings["engine"]["path"] = _ENGINE_PATH
    except (OSError, UnicodeDecodeError, yaml.YAMLError, KeyError, TypeError) as error:
        raise SystemExit(f"Nie można odczytać konfiguracji {_USER_CONFIG}: {error!r}") from None
    _CONTAINER_CONFIG.write_text(
        yaml.safe_dump(settings, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    try:
        port = load_config(_CONTAINER_CONFIG).server.port
    except ConfigError as error:
        raise SystemExit(str(error)) from None
    _require_compose_settings(host_data_dir, port)
    if port == _FORWARDED_PORT:
        raise SystemExit(f"server.port: w kontenerze port {port} jest zajęty, wybierz inny")
    subprocess.Popen(
        [
            "socat",
            f"TCP-LISTEN:{_FORWARDED_PORT},fork,reuseaddr",
            f"TCP:{LOOPBACK_HOST}:{port}",
        ]
    )
    os.execv(
        sys.executable,
        [sys.executable, "-m", "chess_analysis", "--config", str(_CONTAINER_CONFIG)],
    )


def _require_compose_settings(data_dir: str, port: int) -> None:
    """Stop unless compose.yaml agrees with config.yaml and gave the Lichess token a value.

    compose.yaml mounts the data directory and publishes the port that config.yaml
    names; a difference would split the data between the application started on the
    host and the one in the container, or fail every request. The token comes from the
    window that runs `docker compose up`; without it the application would run on
    cached explorer data without saying so.
    """
    try:
        mounted = os.environ["HOST_DATA_DIR"]
        published = os.environ["HOST_PORT"]
        token_given = os.environ["LICHESS_TOKEN_GIVEN"]
    except KeyError as error:
        raise SystemExit(
            f"Brak zmiennej {error.args[0]}: uruchom kontener przez compose.yaml"
        ) from None
    # Both are paths on the host, which is Windows.
    if PureWindowsPath(ntpath.normpath(data_dir)) != PureWindowsPath(ntpath.normpath(mounted)):
        raise SystemExit(
            f"data_dir: config.yaml ma {data_dir}, a compose.yaml montuje {mounted}; "
            "zmień jedno z nich, żeby się zgadzały"
        )
    if str(port) != published:
        raise SystemExit(
            f"server.port: config.yaml ma {port}, a compose.yaml publikuje {published}; "
            "zmień jedno z nich, żeby się zgadzały"
        )
    if token_given != "yes":
        raise SystemExit(
            "LICHESS_TOKEN: nie ustawiono w oknie, w którym działa docker compose up; ustaw go "
            "albo dopisz pustą linię LICHESS_TOKEN= do pliku .env, żeby uruchomić bez tokenu"
        )


if __name__ == "__main__":
    main()

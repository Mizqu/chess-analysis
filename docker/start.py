"""Start the application in its container.

The user's configuration file stays as it is on the host: only the two paths that
differ in the container are replaced. The application listens on the loopback
address only, so a forwarder passes it the connections that Docker delivers to
the container's network interface.
"""

import os
import subprocess
import sys
from pathlib import Path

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


if __name__ == "__main__":
    main()

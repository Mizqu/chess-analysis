"""The start command: ``python -m chess_analysis --config <file>``."""

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import uvicorn

from chess_analysis.__main__ import main

SOURCES = Path(__file__).resolve().parents[1] / "src"
START_TIMEOUT_SECONDS = 20


def command(config: Path) -> list[str]:
    return [sys.executable, "-m", "chess_analysis", "--config", str(config)]


def environment() -> dict[str, str]:
    return {**os.environ, "PYTHONPATH": str(SOURCES), "PYTHONIOENCODING": "utf-8"}


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def get_json_when_ready(url: str, server: subprocess.Popen) -> dict:
    # A system proxy must not intercept requests to the local server.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + START_TIMEOUT_SECONDS
    while True:
        assert server.poll() is None, "the server exited during start"
        try:
            with opener.open(url, timeout=2) as response:
                return json.load(response)
        except (urllib.error.URLError, TimeoutError):
            assert time.monotonic() < deadline, "the server did not answer in time"
            time.sleep(0.1)


def test_server_listens_only_on_the_loopback_address(monkeypatch, config_data, write_config):
    started = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **options: started.update(options))
    config_data["server"]["port"] = 9001

    main(["--config", str(write_config(config_data))])

    assert started == {"host": "127.0.0.1", "port": 9001}


def test_start_command_serves_the_openings(tmp_path, config_data, write_config):
    port = free_port()
    config_data["server"]["port"] = port
    config = write_config(config_data)

    with (tmp_path / "server.log").open("w") as log:
        server = subprocess.Popen(command(config), env=environment(), stdout=log, stderr=log)
        try:
            listing = get_json_when_ready(f"http://127.0.0.1:{port}/api/openings", server)
        finally:
            server.terminate()
            server.wait(timeout=10)

    assert [opening["id"] for opening in listing["openings"]] == ["english", "caro-kann"]


def test_start_with_a_missing_key_exits_with_its_name(config_data, write_config):
    del config_data["engine"]["threads"]

    finished = subprocess.run(
        command(write_config(config_data)),
        env=environment(),
        capture_output=True,
        encoding="utf-8",
        timeout=START_TIMEOUT_SECONDS,
    )

    assert finished.returncode != 0
    assert "engine.threads: brak klucza" in finished.stderr
    assert "Traceback" not in finished.stderr

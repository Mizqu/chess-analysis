"""The start command: ``python -m chess_analysis --config <file>``."""

import json
import os
import signal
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


def local_opener() -> urllib.request.OpenerDirector:
    # A system proxy must not intercept requests to the local server.
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def get_json_when_ready(url: str, server: subprocess.Popen) -> dict:
    opener = local_opener()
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

    assert (started["host"], started["port"]) == ("127.0.0.1", 9001)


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


def test_the_application_stops_while_a_build_is_followed(tmp_path, config_data, write_config):
    port = free_port()
    config_data["server"]["port"] = port
    # An explorer that accepts connections and never answers keeps the build running.
    with socket.socket() as silent, (tmp_path / "server.log").open("w") as log:
        silent.bind(("127.0.0.1", 0))
        silent.listen()
        config_data["explorer"]["url"] = f"http://127.0.0.1:{silent.getsockname()[1]}"
        server = subprocess.Popen(
            command(write_config(config_data)),
            env=environment() | {"LICHESS_TOKEN": "not-a-real-token"},
            stdout=log,
            stderr=log,
            # So that Ctrl+Break reaches the server alone.
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
        )
        try:
            address = f"http://127.0.0.1:{port}/api/openings"
            get_json_when_ready(address, server)
            start = urllib.request.Request(
                f"{address}/english/build",
                data=b'{"refresh": false}',
                headers={"Content-Type": "application/json"},
            )
            local_opener().open(start, timeout=5).close()
            with local_opener().open(f"{address}/english/build/events", timeout=5) as events:
                assert events.readline().rstrip() == b"event: progress"

                server.send_signal(signal.CTRL_BREAK_EVENT)

                server.wait(timeout=START_TIMEOUT_SECONDS)
        finally:
            if server.poll() is None:
                server.kill()
                server.wait(timeout=10)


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

"""The application behind a real server over substitutes for its services, and its streams.

A test module imports the `serve` fixture to use it.
"""

import json
import socket
import threading
import time

import httpx
import pytest
import uvicorn
from claude_substitute import ClaudeSubstitute

from chess_analysis.config import load_config
from chess_analysis.web.app import create_app

TIMEOUT_SECONDS = 10


@pytest.fixture
def serve(config_data, write_config):
    """The application behind a real server, so that requests overlap and can be cut."""
    running: list[tuple[uvicorn.Server, threading.Thread, httpx.Client]] = []

    def run(
        claude: ClaudeSubstitute | None = None,
        *,
        explorer_transport: httpx.BaseTransport | None = None,
        chess_com_transport: httpx.BaseTransport | None = None,
    ) -> httpx.Client:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        config_data["server"]["port"] = port
        app = create_app(
            load_config(write_config(config_data)),
            explorer_transport=explorer_transport,
            claude_client=claude,
            chess_com_transport=chess_com_transport,
        )
        server = uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
        )
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        client = httpx.Client(
            base_url=f"http://127.0.0.1:{port}", timeout=TIMEOUT_SECONDS, trust_env=False
        )
        running.append((server, thread, client))
        wait_for(lambda: server.started)
        return client

    yield run
    for server, thread, client in running:
        client.close()
        server.should_exit = True
        thread.join(TIMEOUT_SECONDS)
        assert not thread.is_alive()


def wait_for(condition) -> None:
    deadline = time.monotonic() + TIMEOUT_SECONDS
    while not condition():
        assert time.monotonic() < deadline, "the condition did not come true in time"
        time.sleep(0.01)


def events_of(lines):
    """The events of a stream, each as soon as it is complete."""
    name = None
    for line in lines:
        if line.startswith("event: "):
            name = line.removeprefix("event: ")
        elif line.startswith("data: "):
            yield name, json.loads(line.removeprefix("data: "))

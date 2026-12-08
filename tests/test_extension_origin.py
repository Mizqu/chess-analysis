"""The Origin of the browser extension, accepted for the import and for the moves of the game
in progress alone (finished game import specification 4.3, game preparation specification 4.2).
"""

import asyncio

import pytest
from fastapi.testclient import TestClient

from chess_analysis.config import load_config
from chess_analysis.web.app import create_app
from chess_analysis.web.local_only import EXTENSION_ORIGIN

OWN_ADDRESS = "http://127.0.0.1:8765"
IMPORT = "/api/games/import"
IN_PROGRESS = "/api/games/in-progress"
# The identifier that the manifest key gives (T1 of the epic); a constant of the application.
EXTENSION_ID = "ehgbdjmpihoglalecefjpjipgpchpdji"
ANOTHER_EXTENSION = "chrome-extension://" + "a" * 32


@pytest.fixture
def app(config_data, write_config):
    return create_app(load_config(write_config(config_data)))


@pytest.fixture
def client(app):
    with TestClient(app, base_url=OWN_ADDRESS) as client:
        yield client


def test_the_origin_is_the_one_of_the_extension_with_its_identifier():
    assert EXTENSION_ORIGIN == f"chrome-extension://{EXTENSION_ID}"


def test_the_import_route_takes_the_origin_of_the_extension(client):
    # An address that is none: the request is answered by the route, not rejected before it.
    response = client.post(IMPORT, json={"url": "x"}, headers={"origin": EXTENSION_ORIGIN})

    assert response.status_code == 422
    assert "adres partii" in response.json()["detail"]


def test_the_route_of_the_game_in_progress_takes_the_origin_of_the_extension(client):
    sent = {"number": "1", "moves": ["e4"]}

    response = client.post(IN_PROGRESS, json=sent, headers={"origin": EXTENSION_ORIGIN})

    assert response.status_code == 204


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/games"),
        ("GET", IMPORT),
        ("PUT", IMPORT),
        ("DELETE", IMPORT),
        ("OPTIONS", IMPORT),
        ("POST", IMPORT + "/"),
        ("POST", IMPORT + "/extra"),
        ("GET", IN_PROGRESS),
        ("PUT", IN_PROGRESS),
        ("DELETE", IN_PROGRESS),
        ("OPTIONS", IN_PROGRESS),
        ("POST", IN_PROGRESS + "/"),
        ("POST", IN_PROGRESS + "/extra"),
        ("POST", "/api/games/sync"),
        ("POST", "/api/games/months"),
        ("POST", "/api/openings"),
        ("GET", "/api/openings"),
        ("GET", "/"),
        ("GET", "/static/app.js"),
    ],
)
def test_every_other_route_and_method_refuses_the_origin_of_the_extension(client, method, path):
    response = client.request(method, path, headers={"origin": EXTENSION_ORIGIN})

    assert response.status_code == 403


@pytest.mark.parametrize(
    "origin",
    [
        ANOTHER_EXTENSION,
        EXTENSION_ORIGIN + "/",
        EXTENSION_ORIGIN.upper(),
        EXTENSION_ORIGIN.replace("chrome-extension", "moz-extension"),
        "http://evil.example",
        "null",
    ],
)
def test_another_origin_is_refused_on_the_routes_of_the_extension(client, origin):
    for path in (IMPORT, IN_PROGRESS):
        response = client.post(path, json={"url": "x"}, headers={"origin": origin})

        assert response.status_code == 403


def test_the_own_address_still_takes_the_import_route(client):
    response = client.post(IMPORT, json={"url": "x"}, headers={"origin": OWN_ADDRESS})

    assert response.status_code == 422


def test_the_host_is_still_checked_for_the_origin_of_the_extension(client):
    response = client.post(
        IMPORT, json={"url": "x"}, headers={"origin": EXTENSION_ORIGIN, "host": "evil.example"}
    )

    assert response.status_code == 403


def test_the_extension_with_another_origin_beside_it_is_refused(app):
    # An HTTP client cannot send two Origin headers, so the application is called directly.
    sent = []

    async def receive():
        return {"type": "http.request", "body": b'{"url": "x"}'}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "method": "POST",
        "path": IMPORT,
        "query_string": b"",
        "headers": [
            (b"host", b"127.0.0.1:8765"),
            (b"origin", EXTENSION_ORIGIN.encode()),
            (b"origin", b"http://evil.example"),
        ],
    }
    asyncio.run(app(scope, receive, send))

    assert sent[0]["status"] == 403


@pytest.mark.parametrize("path", [IMPORT, "/", "/api/games/events"])
def test_a_websocket_from_the_extension_is_closed(app, path):
    sent = []

    async def receive():
        return {"type": "websocket.connect"}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "websocket",
        "path": path,
        "headers": [(b"host", b"127.0.0.1:8765"), (b"origin", EXTENSION_ORIGIN.encode())],
    }
    asyncio.run(app(scope, receive, send))

    assert [message["type"] for message in sent] == ["websocket.close"]
    assert sent[0]["code"] == 1008

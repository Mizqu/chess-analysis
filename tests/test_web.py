import asyncio
import re
from html.parser import HTMLParser
from posixpath import join, normpath

import pytest
from fastapi.testclient import TestClient

from chess_analysis.config import load_config
from chess_analysis.web.app import create_app

OWN_ADDRESS = "http://127.0.0.1:8765"


@pytest.fixture
def app(config_data, write_config):
    return create_app(load_config(write_config(config_data)))


@pytest.fixture
def client(app):
    with TestClient(app, base_url=OWN_ADDRESS) as client:
        yield client


def test_openings_are_listed_in_configuration_order(client):
    response = client.get("/api/openings")

    assert response.status_code == 200
    assert response.json() == {
        "openings": [
            {
                "id": "english",
                "name": "Partia angielska",
                "color": "white",
                "moves": [{"uci": "c2c4", "san": "c4"}],
                "fen": "rnbqkbnr/pppppppp/8/8/2P5/8/PP1PPPPP/RNBQKBNR b KQkq - 0 1",
                "repertoire": None,
                "build": None,
                "practice": {},
            },
            {
                "id": "caro-kann",
                "name": "Obrona Caro-Kann",
                "color": "black",
                "moves": [{"uci": "e2e4", "san": "e4"}, {"uci": "c7c6", "san": "c6"}],
                "fen": "rnbqkbnr/pp1ppppp/2p5/8/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2",
                "repertoire": None,
                "build": None,
                "practice": {},
            },
        ]
    }


@pytest.mark.parametrize(
    ("path", "content_type"),
    [
        ("/", "text/html"),
        ("/static/app.js", "text/javascript"),
        ("/static/theme.css", "text/css"),
        ("/static/app.css", "text/css"),
        ("/static/move_categories.css", "text/css"),
        ("/static/catalog.css", "text/css"),
        ("/static/catalog_view.js", "text/javascript"),
        ("/static/position_games.js", "text/javascript"),
        ("/static/position_search_settings.js", "text/javascript"),
        ("/static/position_games.css", "text/css"),
        ("/static/icons/crossed-eye.svg", "image/svg+xml"),
        ("/static/icons/thumbs-up.svg", "image/svg+xml"),
        ("/static/vendor/cm-chessboard/src/Chessboard.js", "text/javascript"),
        ("/static/vendor/cm-chessboard/assets/chessboard.css", "text/css"),
        ("/static/vendor/cm-chessboard/assets/pieces/standard.svg", "image/svg+xml"),
    ],
)
def test_page_and_its_files_are_served_locally(client, path, content_type):
    response = client.get(path)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith(content_type)


class _References(HTMLParser):
    """The addresses of the files that a page loads or draws from."""

    def __init__(self) -> None:
        super().__init__()
        self.found: list[str] = []

    def handle_starttag(self, tag, attrs):
        wanted = {"link": "href", "script": "src", "img": "src", "use": "href"}.get(tag)
        address = dict(attrs).get(wanted)
        # A fragment alone names a part of the page, and `data:,` is an empty icon.
        if address and not address.startswith(("#", "data:")):
            self.found.append(address.partition("#")[0])


def _addresses_of_page(client) -> list[str]:
    references = _References()
    references.feed(client.get("/").text)
    return references.found


def test_every_file_of_the_page_is_served_by_the_application(client):
    addresses = _addresses_of_page(client)

    assert "/static/theme.css" in addresses
    for address in addresses:
        # No resource comes from the network.
        assert address.startswith("/static/")
        assert client.get(address).status_code == 200, address


def test_every_module_that_the_page_imports_is_served_by_the_application(client):
    waiting = [address for address in _addresses_of_page(client) if address.endswith(".js")]
    loaded = set()
    while waiting:
        address = waiting.pop()
        if address in loaded:
            continue
        loaded.add(address)
        response = client.get(address)
        assert response.status_code == 200, address
        assert response.headers["content-type"].startswith("text/javascript"), address
        # The static imports and re-exports of an ES module, as far as they are relative.
        for imported in re.findall(
            r"""^(?:import|export)\b[^"']*?\bfrom\s+["'](\.[^"']+)["']""",
            response.text,
            re.MULTILINE,
        ):
            waiting.append(normpath(join(address.rpartition("/")[0], imported)))

    assert "/static/position_games.js" in loaded
    assert "/static/position_search_settings.js" in loaded
    assert "/static/visit_history.js" in loaded


def test_every_file_of_the_style_sheets_is_served_by_the_application(client):
    sheets = [address for address in _addresses_of_page(client) if address.endswith(".css")]
    loaded = []
    for sheet in sheets:
        for address in re.findall(r"""url\(\s*["']?([^"')]*)""", client.get(sheet).text):
            # A pattern of the page, such as the grain of a square.
            if address.startswith("#"):
                continue
            assert "://" not in address and not address.startswith("//"), address
            resolved = normpath(join(sheet.rpartition("/")[0], address))
            assert client.get(resolved).status_code == 200, f"{sheet}: {address}"
            loaded.append(resolved)

    assert "/static/icons/book.svg" in loaded


class _Legend(HTMLParser):
    """The entries of the legend of the move categories: badge class and name."""

    def __init__(self) -> None:
        super().__init__()
        self.entries: list[tuple[str, str]] = []
        self._inside = False

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "template":
            self._inside = attributes.get("id") == "category-legend"
        elif self._inside and tag == "span":
            self.entries.append((attributes["class"].removeprefix("move-category "), ""))

    def handle_endtag(self, tag):
        if tag == "template":
            self._inside = False

    def handle_data(self, data):
        if self._inside and data.strip():
            badge, name = self.entries[-1]
            self.entries[-1] = (badge, name + data.strip())


def test_the_legend_names_every_move_category_beside_its_badge(client):
    legend = _Legend()
    legend.feed(client.get("/").text)

    # Position games specification 4.8, and the mark of a move judged without theory.
    assert legend.entries == [
        ("book", "książkowy"),
        ("brilliant", "genialny"),
        ("great", "wspaniały"),
        ("best", "najlepszy"),
        ("excellent", "bardzo dobry"),
        ("good", "dobry"),
        ("inaccuracy", "niedokładność"),
        ("mistake", "błąd"),
        ("blunder", "poważny błąd"),
        ("miss", "przeoczenie"),
        ("without-theory", "bez danych o teorii"),
    ]


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_generated_documentation_pages_are_off(client, path):
    assert client.get(path).status_code == 404


@pytest.mark.parametrize(
    "host",
    [
        "evil.example",
        "evil.example:8765",
        "127.0.0.1.evil.example:8765",
        "127.0.0.1",
        "127.0.0.1:9999",
        "0.0.0.0:8765",
        "",
    ],
)
def test_foreign_host_is_rejected(client, host):
    response = client.get("/api/openings", headers={"host": host})

    assert response.status_code == 403
    assert "openings" not in response.text


@pytest.mark.parametrize(
    "origin",
    [
        "http://evil.example",
        "http://evil.example:8765",
        "https://127.0.0.1:8765",
        "http://127.0.0.1:9999",
        "http://127.0.0.1",
        "null",
        "",
    ],
)
def test_foreign_origin_is_rejected(client, origin):
    response = client.get("/api/openings", headers={"origin": origin})

    assert response.status_code == 403


@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", "/"), ("GET", "/static/app.js"), ("POST", "/api/openings"), ("OPTIONS", "/absent")],
)
def test_rejection_covers_every_path_and_method(client, method, path):
    response = client.request(method, path, headers={"origin": "http://evil.example"})

    assert response.status_code == 403


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"origin": OWN_ADDRESS},
        {"host": "localhost:8765"},
        {"host": "localhost:8765", "origin": "http://localhost:8765"},
    ],
)
def test_own_address_is_accepted(client, headers):
    assert client.get("/api/openings", headers=headers).status_code == 200


@pytest.mark.parametrize(
    ("port", "host", "status"),
    [
        (9001, "127.0.0.1:9001", 200),
        (9001, "127.0.0.1:8765", 403),
        (80, "127.0.0.1", 200),
        (80, "evil.example", 403),
    ],
)
def test_accepted_address_follows_the_configured_port(
    port, host, status, config_data, write_config
):
    config_data["server"]["port"] = port
    app = create_app(load_config(write_config(config_data)))

    response = TestClient(app).get("/api/openings", headers={"host": host})

    assert response.status_code == status


@pytest.mark.parametrize(
    "headers",
    [
        [],
        [(b"host", b"127.0.0.1:8765"), (b"host", b"evil.example")],
        [(b"host", b"127.0.0.1:8765"), (b"origin", OWN_ADDRESS.encode()), (b"origin", b"null")],
    ],
)
def test_absent_or_repeated_headers_are_rejected(app, headers):
    # An HTTP client cannot send these requests, so the application is called directly.
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/openings",
        "query_string": b"",
        "headers": headers,
    }
    sent = []

    async def receive():
        return {"type": "http.request", "body": b""}

    async def send(message):
        sent.append(message)

    asyncio.run(app(scope, receive, send))

    assert sent[0]["status"] == 403


def test_websocket_from_a_foreign_origin_is_closed(app):
    sent = []

    async def receive():
        return {"type": "websocket.connect"}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "websocket",
        "path": "/",
        "headers": [(b"host", b"127.0.0.1:8765"), (b"origin", b"http://evil.example")],
    }
    asyncio.run(app(scope, receive, send))

    assert [message["type"] for message in sent] == ["websocket.close"]
    assert sent[0]["code"] == 1008

import json
import logging
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import chess
import httpx
import pytest

from chess_analysis.config import load_config
from chess_analysis.explorer import (
    Explorer,
    ExplorerError,
    ExplorerOffline,
    ExplorerRateLimited,
    ExplorerUnauthorized,
)

TOKEN = "not-a-real-token-of-the-tests"


class FakeClock:
    """Time that passes only when the explorer pauses."""

    def __init__(self) -> None:
        self.now = 1000.0

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class FakeLichess:
    """Answers with queued replies first and then with a response for the position."""

    def __init__(self, clock: FakeClock, bodies: dict[str, dict]) -> None:
        self._clock = clock
        self._bodies = bodies
        self.replies: list[httpx.Response | Exception] = []
        self.requests: list[httpx.Request] = []
        self.times: list[float] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        self.times.append(self._clock.now)
        if self.replies:
            reply = self.replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply
        position = chess.Board(request.url.params["fen"]).epd()
        return httpx.Response(200, json=self._bodies[position])


@pytest.fixture
def board(explorer_fixture):
    """The position that a fixture was captured for."""

    def build(name: str) -> chess.Board:
        return chess.Board(explorer_fixture(name)["request"]["params"]["fen"])

    return build


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def lichess(clock, board, explorer_fixture) -> FakeLichess:
    names = ["english_start", "caro_kann_start", "castling", "unnamed_position", "no_games"]
    bodies = {board(name).epd(): explorer_fixture(name)["body"] for name in names}
    return FakeLichess(clock, bodies)


@pytest.fixture
def make_explorer(config_data, write_config, clock, lichess):
    """An explorer on the test configuration, with `settings` changed in its section."""
    made = []

    def make(token: str | None = TOKEN, transport=None, **settings) -> Explorer:
        data = {**config_data, "explorer": {**config_data["explorer"], **settings}}
        config = load_config(write_config(data))
        explorer = Explorer(
            config.explorer,
            config.data_dir,
            token,
            transport=transport or httpx.MockTransport(lichess),
            clock=clock.time,
            sleep=clock.sleep,
        )
        made.append(explorer)
        return explorer

    yield make
    for explorer in made:
        explorer.close()


def written_files(config_data) -> str:
    """The text of everything in the data directory."""
    files = [path for path in Path(config_data["data_dir"]).rglob("*") if path.is_file()]
    return "\n".join(path.read_text(encoding="utf-8") for path in files)


def status(code: int) -> httpx.Response:
    return httpx.Response(code, text="refused")


# Query parameters


def test_request_matches_the_one_the_fixtures_were_captured_with(
    make_explorer, lichess, board, explorer_fixture
):
    captured = explorer_fixture("english_start")["request"]

    make_explorer().statistics(board("english_start"))

    request = lichess.requests[0]
    expected = {name: str(value) for name, value in captured["params"].items()}
    # The fixtures close the date range to stay reproducible; the application does not.
    del expected["until"]
    assert request.method == "GET"
    assert str(request.url.copy_with(query=None)) == captured["url"]
    assert dict(request.url.params) == expected
    assert request.headers["authorization"] == f"Bearer {TOKEN}"


def test_masters_request_matches_the_one_its_fixtures_were_captured_with(
    make_explorer, lichess, board, explorer_fixture
):
    captured = explorer_fixture("masters_start")["request"]
    lichess.replies = [httpx.Response(200, json=explorer_fixture("masters_start")["body"])]

    make_explorer().master_statistics(board("masters_start"))

    request = lichess.requests[0]
    expected = {name: str(value) for name, value in captured["params"].items()}
    # The fixtures close the date range to stay reproducible; the application does not.
    del expected["until"]
    assert request.method == "GET"
    assert str(request.url.copy_with(query=None)) == captured["url"]
    assert dict(request.url.params) == expected
    assert request.headers["authorization"] == f"Bearer {TOKEN}"


def test_request_follows_the_configuration(make_explorer, lichess, board):
    explorer = make_explorer(
        url="http://explorer.example/api/", ratings=[2000, 1600], speeds=["classical"]
    )

    explorer.statistics(board("english_start"))

    url = lichess.requests[0].url
    assert str(url.copy_with(query=None)) == "http://explorer.example/api/lichess"
    assert url.params["ratings"] == "1600,2000"
    assert url.params["speeds"] == "classical"


# Statistics


def test_statistics_hold_the_counts_shares_and_names(make_explorer, board, explorer_fixture):
    body = explorer_fixture("english_start")["body"]

    statistics = make_explorer().statistics(board("english_start"))

    assert (statistics.white, statistics.draws, statistics.black) == (21568774, 1610446, 19055452)
    assert statistics.games == 42234672
    assert [move.san for move in statistics.moves] == [move["san"] for move in body["moves"]]
    reply = statistics.moves[0]
    assert (reply.uci, reply.san, reply.games) == ("e7e5", "e5", 18317542)
    assert reply.opening.name == "English Opening: King's English Variation"
    assert reply.opening.eco == "A20"
    # The share of 1...e5 measured in the explorer study.
    assert round(statistics.share(reply), 3) == 0.434
    assert sum(statistics.share(move) for move in statistics.moves) == pytest.approx(1)


def test_castling_is_given_in_standard_uci(make_explorer, board):
    statistics = make_explorer().statistics(board("castling"))

    castling = [move for move in statistics.moves if move.san == "O-O"]
    assert [(move.uci, move.games) for move in castling] == [("e1g1", 24645)]
    assert "e1h1" not in [move.uci for move in statistics.moves]


def test_position_without_games_has_no_moves(make_explorer, board):
    statistics = make_explorer().statistics(board("no_games"))

    assert (statistics.games, statistics.moves, statistics.opening) == (0, (), None)


def test_unnamed_position_has_no_opening(make_explorer, board):
    statistics = make_explorer().statistics(board("unnamed_position"))

    assert statistics.games == 55
    assert statistics.opening is None
    assert statistics.moves[0].opening is None


def test_player_games_are_not_kept(make_explorer, lichess, board, explorer_fixture, config_data):
    body = explorer_fixture("english_start")["body"]
    game = {"id": "abcdefgh", "white": {"name": "SomePlayer", "rating": 1300}}
    body["moves"][0]["game"] = game
    body["topGames"] = body["recentGames"] = [game]
    lichess.replies = [httpx.Response(200, json=body)]

    statistics = make_explorer().statistics(board("english_start"))

    assert "SomePlayer" not in statistics.model_dump_json()
    assert "SomePlayer" not in written_files(config_data)


def test_master_statistics_hold_the_counts_of_the_masters_database(
    make_explorer, lichess, board, explorer_fixture
):
    lichess.replies = [httpx.Response(200, json=explorer_fixture("masters_castling")["body"])]

    statistics = make_explorer().master_statistics(board("masters_castling"))

    assert (statistics.white, statistics.draws, statistics.black) == (1206, 2539, 546)
    castling = [(move.uci, move.games) for move in statistics.moves if move.san == "O-O"]
    assert castling == [("e1g1", 732)]


# The two databases


def test_databases_have_their_own_cache_entries(make_explorer, lichess, board, explorer_fixture):
    explorer = make_explorer()
    players = explorer.statistics(board("castling"))
    lichess.replies = [httpx.Response(200, json=explorer_fixture("masters_castling")["body"])]

    mastered = explorer.master_statistics(board("castling"))

    assert mastered.games == 4291
    assert players.games != mastered.games
    assert explorer.master_statistics(board("castling")) == mastered
    assert explorer.statistics(board("castling")) == players
    assert len(lichess.requests) == 2


def test_player_filters_do_not_touch_the_masters_cache(
    make_explorer, lichess, board, explorer_fixture
):
    lichess.replies = [httpx.Response(200, json=explorer_fixture("masters_start")["body"])]
    first = make_explorer().master_statistics(board("masters_start"))

    changed = make_explorer(ratings=[2500], speeds=["classical"])

    assert changed.master_statistics(board("masters_start")) == first
    assert len(lichess.requests) == 1


def test_both_databases_share_one_interval(make_explorer, lichess, board):
    explorer = make_explorer(request_interval_seconds=2.5)

    explorer.statistics(board("english_start"))
    explorer.master_statistics(board("caro_kann_start"))
    explorer.statistics(board("castling"))

    assert lichess.times == [1000.0, 1002.5, 1005.0]
    assert [request.url.path for request in lichess.requests] == [
        "/lichess",
        "/masters",
        "/lichess",
    ]


# Cache


def test_repeated_question_does_not_reach_the_network(make_explorer, lichess, board):
    explorer = make_explorer()

    first = explorer.statistics(board("castling"))
    second = explorer.statistics(board("castling"))

    assert second == first
    assert len(lichess.requests) == 1


def test_cache_survives_a_restart_and_needs_neither_network_nor_token(make_explorer, board):
    first = make_explorer().statistics(board("castling"))

    def unreachable(request):
        raise AssertionError("a cached position was requested")

    restarted = make_explorer(token=None, transport=httpx.MockTransport(unreachable))

    assert restarted.statistics(board("castling")) == first
    assert restarted.cached(board("castling")) == first


def test_transposition_shares_the_cache_entry(make_explorer, lichess, board):
    explorer = make_explorer()
    first = explorer.statistics(board("english_start"))
    # The same position reached with other move counters.
    transposed = chess.Board()
    for san in ["Nf3", "Nf6", "Ng1", "Ng8", "c4"]:
        transposed.push_san(san)

    assert explorer.statistics(transposed) == first
    assert len(lichess.requests) == 1


def test_cached_asks_only_the_cache(make_explorer, lichess, board):
    explorer = make_explorer()

    assert explorer.cached(board("castling")) is None
    assert lichess.requests == []

    fetched = explorer.statistics(board("castling"))

    assert explorer.cached(board("castling")) == fetched


def test_refresh_asks_again_and_replaces_the_entry(
    make_explorer, lichess, board, explorer_fixture
):
    explorer = make_explorer()
    explorer.statistics(board("english_start"))
    newer = explorer_fixture("english_start")["body"]
    newer["white"] += 7
    lichess.replies = [httpx.Response(200, json=newer)]

    refreshed = explorer.statistics(board("english_start"), refresh=True)

    assert len(lichess.requests) == 2
    assert refreshed.white == 21568781
    assert explorer.statistics(board("english_start")) == refreshed
    assert len(lichess.requests) == 2


def test_failed_refresh_keeps_the_entry(make_explorer, lichess, board):
    explorer = make_explorer()
    first = explorer.statistics(board("english_start"))
    lichess.replies = [httpx.ConnectError("no network")]

    with pytest.raises(ExplorerOffline):
        explorer.statistics(board("english_start"), refresh=True)

    assert explorer.cached(board("english_start")) == first


@pytest.mark.parametrize(
    "change",
    [
        {"ratings": [1600]},
        {"speeds": ["blitz"]},
        {"url": "https://other-explorer.example"},
    ],
)
def test_changed_filters_do_not_read_old_entries(change, make_explorer, lichess, board):
    original = make_explorer()
    original.statistics(board("english_start"))
    changed = make_explorer(**change)

    assert changed.cached(board("english_start")) is None
    changed.statistics(board("english_start"))

    assert len(lichess.requests) == 2
    assert original.cached(board("english_start")) is not None
    assert len(lichess.requests) == 2


def test_order_of_the_filters_does_not_matter(make_explorer, lichess, board):
    make_explorer().statistics(board("english_start"))

    make_explorer(ratings=[1400, 1200], speeds=["rapid", "blitz"]).statistics(
        board("english_start")
    )

    assert len(lichess.requests) == 1


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"{",
        b"\xff\xfe",
        b"[]",
        b'{"schema_version": 1}',
        b'{"schema_version": 1, "statistics": {}}',
        b'{"schema_version": 99, "statistics": '
        b'{"white": 1, "draws": 0, "black": 0, "opening": null, "moves": []}}',
    ],
)
def test_unreadable_entry_is_fetched_again(content, make_explorer, lichess, board, config_data):
    explorer = make_explorer()
    first = explorer.statistics(board("castling"))
    [entry] = (Path(config_data["data_dir"]) / "explorer_cache").iterdir()
    entry.write_bytes(content)

    assert explorer.statistics(board("castling")) == first
    assert len(lichess.requests) == 2
    assert explorer.cached(board("castling")) == first


def test_entry_carries_its_schema_version(make_explorer, board, config_data):
    make_explorer().statistics(board("castling"))

    [entry] = (Path(config_data["data_dir"]) / "explorer_cache").iterdir()
    assert entry.suffix == ".json"
    assert json.loads(entry.read_text(encoding="utf-8"))["schema_version"] == 1


def test_unwritable_cache_is_reported(make_explorer, board, config_data):
    # A file where the cache directory belongs.
    data_dir = Path(config_data["data_dir"])
    data_dir.mkdir()
    (data_dir / "explorer_cache").write_text("in the way", encoding="utf-8")

    with pytest.raises(ExplorerError, match="cache explorera"):
        make_explorer().statistics(board("castling"))


# Pauses between requests


def test_requests_keep_the_configured_interval(make_explorer, lichess, board):
    explorer = make_explorer(request_interval_seconds=2.5)

    for name in ["english_start", "caro_kann_start", "castling"]:
        explorer.statistics(board(name))

    assert lichess.times == [1000.0, 1002.5, 1005.0]


def test_only_the_missing_part_of_the_interval_is_waited(make_explorer, lichess, board, clock):
    explorer = make_explorer(request_interval_seconds=2.5)
    explorer.statistics(board("english_start"))
    clock.now += 2.0
    explorer.statistics(board("caro_kann_start"))
    clock.now += 10.0
    explorer.statistics(board("castling"))

    assert lichess.times == [1000.0, 1002.5, 1012.5]


def test_cached_answer_does_not_wait(make_explorer, board, clock):
    explorer = make_explorer()
    explorer.statistics(board("english_start"))
    before = clock.now

    explorer.statistics(board("english_start"))

    assert clock.now == before


def test_failed_request_counts_towards_the_interval(make_explorer, lichess, board):
    explorer = make_explorer(request_interval_seconds=2.5)
    lichess.replies = [httpx.ConnectError("no network")]
    with pytest.raises(ExplorerOffline):
        explorer.statistics(board("english_start"))

    explorer.statistics(board("english_start"))

    assert lichess.times == [1000.0, 1002.5]


def test_concurrent_questions_are_asked_one_at_a_time(
    config_data, write_config, board, explorer_fixture
):
    names = ["english_start", "caro_kann_start", "castling"]
    bodies = {board(name).epd(): explorer_fixture(name)["body"] for name in names}
    counting = threading.Lock()
    running = []
    most_at_once = []

    def slow(request):
        position = chess.Board(request.url.params["fen"]).epd()
        with counting:
            running.append(position)
            most_at_once.append(len(running))
        time.sleep(0.02)
        with counting:
            running.remove(position)
        return httpx.Response(200, json=bodies[position])

    config_data["explorer"]["request_interval_seconds"] = 0.001
    config = load_config(write_config(config_data))
    explorer = Explorer(
        config.explorer, config.data_dir, TOKEN, transport=httpx.MockTransport(slow)
    )
    failures = []

    def ask(name, database):
        try:
            database(board(name))
        except Exception as error:
            failures.append(error)

    questions = [
        (name, database)
        for name in names
        for database in (explorer.statistics, explorer.master_statistics)
    ]
    threads = [threading.Thread(target=ask, args=question) for question in questions * 3]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    explorer.close()

    assert failures == []
    # One request for each position and database, never two of them at once.
    assert most_at_once == [1] * 6


# Errors


def test_rejected_token_is_reported(make_explorer, lichess, board, explorer_fixture, config_data):
    refusal = explorer_fixture("unauthorized")
    lichess.replies = [
        httpx.Response(
            refusal["status"],
            text=refusal["body"],
            headers={"content-type": refusal["content_type"]},
        )
    ]

    with pytest.raises(ExplorerUnauthorized, match="token.*LICHESS_TOKEN") as caught:
        make_explorer().statistics(board("english_start"))

    assert len(lichess.requests) == 1
    assert TOKEN not in str(caught.value)
    assert written_files(config_data) == ""


@pytest.mark.parametrize(
    "token", [None, "", "   ", "lip_two words", "lip_line\nbreak", "lip_zażółć"]
)
def test_unusable_token_is_reported_without_a_request(token, make_explorer, lichess, board):
    with pytest.raises(ExplorerUnauthorized, match="LICHESS_TOKEN") as caught:
        make_explorer(token=token).statistics(board("english_start"))

    assert lichess.requests == []
    assert "lip_" not in str(caught.value)


def test_surrounding_whitespace_of_the_token_is_ignored(make_explorer, lichess, board):
    make_explorer(token=f" {TOKEN}\r\n").statistics(board("english_start"))

    assert lichess.requests[0].headers["authorization"] == f"Bearer {TOKEN}"


def test_rate_limit_is_retried_after_a_minute(make_explorer, lichess, board):
    explorer = make_explorer()
    lichess.replies = [status(429)]

    statistics = explorer.statistics(board("english_start"))

    assert lichess.times == [1000.0, 1060.0]
    assert statistics.games == 42234672
    assert explorer.cached(board("english_start")) == statistics


def test_second_rate_limit_is_an_error(make_explorer, lichess, board):
    explorer = make_explorer()
    lichess.replies = [status(429), status(429)]

    with pytest.raises(ExplorerRateLimited, match="429"):
        explorer.statistics(board("english_start"))

    assert lichess.times == [1000.0, 1060.0]
    assert explorer.cached(board("english_start")) is None


def test_interval_longer_than_a_minute_holds_for_the_retry(make_explorer, lichess, board):
    lichess.replies = [status(429)]

    make_explorer(request_interval_seconds=90).statistics(board("english_start"))

    assert lichess.times == [1000.0, 1090.0]


@pytest.mark.parametrize(
    "reply, error",
    [(status(401), ExplorerUnauthorized), (httpx.ConnectError("lost"), ExplorerOffline)],
)
def test_retry_after_a_rate_limit_can_fail_differently(
    reply, error, make_explorer, lichess, board
):
    lichess.replies = [status(429), reply]

    with pytest.raises(error):
        make_explorer().statistics(board("english_start"))

    assert len(lichess.requests) == 2


@pytest.mark.parametrize(
    "failure",
    [
        httpx.ConnectError("getaddrinfo failed"),
        httpx.ConnectTimeout("timed out"),
        httpx.ReadTimeout("timed out"),
        httpx.RemoteProtocolError("server disconnected"),
    ],
)
def test_missing_network_is_reported_and_cached_positions_still_work(
    failure, make_explorer, lichess, board
):
    explorer = make_explorer()
    cached = explorer.statistics(board("english_start"))
    lichess.replies = [failure]

    with pytest.raises(ExplorerOffline, match="Brak połączenia"):
        explorer.statistics(board("castling"))

    assert explorer.cached(board("castling")) is None
    assert explorer.statistics(board("english_start")) == cached
    assert len(lichess.requests) == 2


@pytest.mark.parametrize("code", [302, 400, 404, 500, 503])
def test_other_status_is_an_error_without_a_retry(code, make_explorer, lichess, board):
    explorer = make_explorer()
    lichess.replies = [status(code)]

    with pytest.raises(ExplorerError, match=str(code)) as caught:
        explorer.statistics(board("english_start"))

    assert type(caught.value) is ExplorerError
    assert len(lichess.requests) == 1
    assert explorer.cached(board("english_start")) is None


def reported(**changes) -> dict:
    """A valid response for the position after 1.c4."""
    move = {"uci": "e7e5", "white": 1, "draws": 0, "black": 0, "opening": None}
    return {"white": 1, "draws": 0, "black": 0, "opening": None, "moves": [move], **changes}


@pytest.mark.parametrize(
    "content",
    [
        "<html>maintenance</html>",
        "[]",
        json.dumps({"white": 1, "draws": 0, "black": 0, "opening": None}),
        json.dumps(reported(white=-1)),
        # Illegal in the position and not a move at all.
        json.dumps(reported(moves=[{**reported()["moves"][0], "uci": "e2e4"}])),
        json.dumps(reported(moves=[{**reported()["moves"][0], "uci": "castles"}])),
    ],
)
def test_unintelligible_response_is_an_error(content, make_explorer, lichess, board):
    explorer = make_explorer()
    lichess.replies = [httpx.Response(200, text=content)]

    with pytest.raises(ExplorerError, match="Niezrozumiała"):
        explorer.statistics(board("english_start"))

    assert explorer.cached(board("english_start")) is None


# Secrecy of the token


@pytest.mark.parametrize("failure", [httpx.LocalProtocolError, httpx.DecodingError])
def test_failure_that_quotes_the_token_does_not_pass_it_on(failure, make_explorer, lichess, board):
    lichess.replies = [failure(f"Illegal header value b'Bearer {TOKEN}'")]

    with pytest.raises(ExplorerError) as caught:
        make_explorer().statistics(board("english_start"))

    assert TOKEN not in "".join(traceback.format_exception(caught.value))


def test_token_reaches_the_server_but_no_log_or_file(
    config_data, write_config, board, explorer_fixture, caplog, monkeypatch
):
    """Over a real local connection, with the HTTP libraries logging everything."""
    for variable in ["HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"]:
        monkeypatch.delenv(variable, raising=False)
    body = json.dumps(explorer_fixture("english_start")["body"]).encode()
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            received.append(self.headers["Authorization"])
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *arguments):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    config_data["explorer"]["url"] = f"http://127.0.0.1:{server.server_port}"
    config = load_config(write_config(config_data))
    explorer = Explorer(config.explorer, config.data_dir, TOKEN)
    caplog.set_level(logging.DEBUG)
    try:
        statistics = explorer.statistics(board("english_start"))
    finally:
        explorer.close()
        server.shutdown()
        server.server_close()

    assert statistics.games == 42234672
    assert received == [f"Bearer {TOKEN}"]
    assert "HTTP Request: GET" in caplog.text
    assert TOKEN not in caplog.text
    assert TOKEN not in written_files(config_data)

"""The client of the public chess.com API."""

import traceback

import httpx
import pytest
from chess_com_substitute import ChessComSubstitute, archive_game

from chess_analysis.chess_com import (
    ChessCom,
    ChessComError,
    ChessComOffline,
    ChessComRateLimited,
    ChessComUnexpectedShape,
    ChessComUnknownUser,
    Month,
)
from chess_analysis.config import ChessComConfig

NOVEMBER = Month(2026, 11)


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def substitute() -> ChessComSubstitute:
    return ChessComSubstitute()


@pytest.fixture
def client(config_data, substitute, clock) -> ChessCom:
    return ChessCom(
        ChessComConfig(**config_data["chess_com"]),
        transport=httpx.MockTransport(substitute),
        clock=clock,
    )


def test_a_month_is_asked_for_at_the_public_address_with_the_configured_agent(
    client, substitute
):
    client.month_archive(Month(2026, 3))

    [request] = substitute.requests
    # The API redirects an address with capital letters, so the name is written small.
    assert str(request.url) == "https://api.chess.com/pub/player/test-player/games/2026/03"
    assert request.headers["User-Agent"] == "chess-study-client"
    assert "If-None-Match" not in request.headers
    assert "Authorization" not in request.headers


def test_a_month_comes_with_its_games_and_its_etag(client, substitute):
    substitute.months["2026-11"] = [archive_game(1), archive_game(2)]

    archive = client.month_archive(NOVEMBER)

    assert archive.games == (archive_game(1), archive_game(2))
    assert archive.etag.startswith('W/"')


def test_an_unchanged_month_is_reported_by_its_etag(client, substitute):
    substitute.months["2026-11"] = [archive_game(1)]
    etag = client.month_archive(NOVEMBER).etag

    assert client.month_archive(NOVEMBER, etag) is None
    assert substitute.requests[-1].headers["If-None-Match"] == etag

    substitute.months["2026-11"].append(archive_game(2))
    changed = client.month_archive(NOVEMBER, etag)

    assert len(changed.games) == 2
    assert changed.etag != etag


def test_a_month_that_is_answered_with_404_has_no_games(client, substitute):
    substitute.replies.append(httpx.Response(404))

    archive = client.month_archive(NOVEMBER, 'W/"old"')

    assert archive.games == ()
    assert archive.etag is None


def test_after_a_429_nothing_is_sent_for_a_minute(client, substitute, clock):
    substitute.replies.append(httpx.Response(429))

    with pytest.raises(ChessComRateLimited) as limited:
        client.month_archive(NOVEMBER)
    assert limited.value.retry_after == 60

    clock.now += 45
    with pytest.raises(ChessComRateLimited) as still_limited:
        client.verify_player()
    assert still_limited.value.retry_after == 15
    assert len(substitute.requests) == 1

    clock.now += 15
    assert client.month_archive(NOVEMBER).games == ()
    assert len(substitute.requests) == 2


@pytest.mark.parametrize(
    ("reply", "error"),
    [
        (httpx.ConnectError("refused"), ChessComOffline),
        (httpx.ReadTimeout("slow"), ChessComOffline),
        (httpx.Response(500), ChessComError),
        (httpx.Response(503), ChessComError),
        (httpx.Response(301, headers={"Location": "https://elsewhere.example/"}), ChessComError),
        # Not asked with an ETag, so there is nothing it could leave unchanged.
        (httpx.Response(304), ChessComError),
    ],
)
def test_a_failed_request_is_reported_without_the_name_of_the_user(
    reply, error, client, substitute
):
    substitute.replies.append(reply)

    with pytest.raises(error) as caught:
        client.month_archive(NOVEMBER)

    shown = "".join(traceback.format_exception(caught.value))
    assert "test-player" not in shown.lower()


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, content=b"<html>maintenance</html>"),
        httpx.Response(200, json=[]),
        httpx.Response(200, json={"archives": []}),
        httpx.Response(200, json={"games": {"first": {}}}),
    ],
)
def test_a_month_of_an_unexpected_shape_is_refused(response, client, substitute):
    substitute.replies.append(response)

    with pytest.raises(ChessComUnexpectedShape) as caught:
        client.month_archive(NOVEMBER)

    assert "2026-11" in str(caught.value)


def test_a_known_player_is_verified_by_the_list_of_archives(client, substitute):
    client.verify_player()

    [request] = substitute.requests
    assert str(request.url) == "https://api.chess.com/pub/player/test-player/games/archives"


def test_an_unknown_player_is_named_as_configured(client, substitute):
    substitute.known_user = False

    with pytest.raises(ChessComUnknownUser) as caught:
        client.verify_player()

    assert "„Test-Player”" in str(caught.value)


def test_a_player_cannot_be_verified_without_chess_com(client, substitute):
    substitute.replies.append(httpx.Response(502))

    with pytest.raises(ChessComError) as caught:
        client.verify_player()

    assert not isinstance(caught.value, ChessComUnknownUser)


@pytest.mark.parametrize(
    ("month", "previous", "text"),
    [(Month(2026, 11), Month(2026, 10), "2026-11"), (Month(2027, 1), Month(2026, 12), "2027-01")],
)
def test_the_month_before(month, previous, text):
    assert month.previous() == previous
    assert str(month) == text

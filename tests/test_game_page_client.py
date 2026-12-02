"""The page data of one game, from the client of chess.com (finished game import
specification 4.2, point 3).
"""

import httpx
import pytest
from chess_com_substitute import ChessComSubstitute
from game_page_samples import page

from chess_analysis.chess_com import (
    ChessCom,
    ChessComError,
    ChessComGameNotFound,
    ChessComOffline,
    ChessComRateLimited,
    ChessComUnexpectedShape,
)
from chess_analysis.config import ChessComConfig

NUMBER = 900000000011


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


def test_the_game_object_of_the_page_data_is_returned(client, substitute):
    substitute.pages[NUMBER] = httpx.Response(
        200, json={"game": page(NUMBER), "players": {"top": {}, "bottom": {}}}
    )

    assert client.game_page(NUMBER) == page(NUMBER)


def test_one_request_goes_to_the_callback_address_with_the_configured_agent(client, substitute):
    substitute.pages[NUMBER] = httpx.Response(200, json={"game": page(NUMBER)})

    client.game_page(NUMBER)

    [request] = substitute.requests
    assert request.method == "GET"
    assert str(request.url) == f"https://www.chess.com/callback/live/game/{NUMBER}"
    assert request.headers["User-Agent"] == "chess-study-client"
    assert "If-None-Match" not in request.headers
    assert "Authorization" not in request.headers


def test_no_answer_is_kept_between_two_questions(client, substitute):
    substitute.pages[NUMBER] = httpx.Response(200, json={"game": page(NUMBER)})

    client.game_page(NUMBER)
    client.game_page(NUMBER)

    assert substitute.asked_pages() == [NUMBER, NUMBER]


def test_the_answer_of_a_game_that_is_on_or_unknown_is_its_own_error(client, substitute):
    # What T1 measured: a 404 with this body, as for a number that no game has.
    with pytest.raises(ChessComGameNotFound) as caught:
        client.game_page(NUMBER)

    assert str(caught.value) == (
        "Partia jeszcze trwa albo chess.com jej nie zna. Wyślij ją po zakończeniu."
    )


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(404, json={"message": "Another message."}),
        httpx.Response(404, text="Not found"),
        httpx.Response(404, json={"message": "Game is not found.", "extra": 1}),
    ],
)
def test_another_404_is_an_error_of_the_status(client, substitute, reply):
    substitute.pages[NUMBER] = reply

    with pytest.raises(ChessComError) as caught:
        client.game_page(NUMBER)

    assert not isinstance(caught.value, ChessComGameNotFound)
    assert str(caught.value) == "chess.com odpowiedział statusem 404."


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(200, text="<html>"),
        httpx.Response(200, json=[]),
        httpx.Response(200, json={}),
        httpx.Response(200, json={"game": []}),
        httpx.Response(200, json={"game": "x"}),
    ],
)
def test_a_page_of_another_shape_is_refused(client, substitute, reply):
    substitute.pages[NUMBER] = reply

    with pytest.raises(ChessComUnexpectedShape):
        client.game_page(NUMBER)


def test_another_status_is_refused_with_the_status_alone(client, substitute):
    substitute.pages[NUMBER] = httpx.Response(503, json={"game": page(NUMBER)})

    with pytest.raises(ChessComError) as caught:
        client.game_page(NUMBER)

    assert str(caught.value) == "chess.com odpowiedział statusem 503."


def test_a_lost_connection_is_offline(client, substitute):
    substitute.pages[NUMBER] = httpx.ConnectError("down")

    with pytest.raises(ChessComOffline):
        client.game_page(NUMBER)


def test_after_a_429_nothing_is_sent_for_a_minute_to_any_address(client, substitute, clock):
    substitute.pages[NUMBER] = httpx.Response(429)
    with pytest.raises(ChessComRateLimited):
        client.game_page(NUMBER)
    asked = len(substitute.requests)
    clock.now += 59

    with pytest.raises(ChessComRateLimited):
        client.game_page(NUMBER)
    with pytest.raises(ChessComRateLimited):
        client.verify_player()
    assert len(substitute.requests) == asked

    clock.now += 2
    substitute.pages[NUMBER] = httpx.Response(200, json={"game": page(NUMBER)})
    assert client.game_page(NUMBER) == page(NUMBER)


def test_a_429_of_the_archive_pauses_the_page_too(client, substitute, clock):
    substitute.replies.append(httpx.Response(429))
    with pytest.raises(ChessComRateLimited):
        client.verify_player()

    with pytest.raises(ChessComRateLimited):
        client.game_page(NUMBER)

    assert substitute.asked_pages() == []

"""The time of the moves in the list of moves of a game, and the text of the clocks
(games specification 4.11), in Chromium against the served application.
"""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from chess_com_substitute import USERNAME, archive_game
from playwright import sync_api
from served_app import serve  # noqa: F401  (the fixture)

from chess_analysis.game_collection.games import Game, select_games
from chess_analysis.game_collection.storage import GameStore
from chess_analysis.move_classification import CATEGORIES_VERSION

# 600+5. White's clocks after his moves are 590 and 585, Black's 595 and 598. Worked
# out by hand, as in the specification: a move costs the clock after the player's
# previous move, minus the clock after it, plus 5; a player's first move costs 0. So
# the moves took 0, 0, 590-585+5 = 10 and 595-598+5 = 2 seconds.
TIMED = (
    "1. e4 {[%clk 0:09:50]} e5 {[%clk 0:09:55]} "
    "2. Nf3 {[%clk 0:09:45]} Nc6 {[%clk 0:09:58]} *"
)
UNTIMED = "1. e4 e5 2. Nf3 Nc6 *"
MOVES = ["e4", "e5", "Nf3", "Nc6"]
TIMED_GAME, UNTIMED_GAME = 1, 2


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as playwright:
        chromium = playwright.chromium.launch()
        yield chromium
        chromium.close()


@pytest.fixture
def page(browser):
    context = browser.new_context()
    yield context.new_page()
    context.close()


@pytest.fixture
def address(serve, config_data) -> str:  # noqa: F811
    """The application that holds a game with clocks and one without, both analysed."""
    analysed = {
        "state": "ready",
        "categories_version": CATEGORIES_VERSION,
        "depth": 16,
        "moves": [{"uci": "e2e4", "category": "good", "loss": 0, "clock": None}] * 4,
        "positions": [{"cp": 0, "mate": None, "best": None}] * 5,
    }
    entries = [
        archive_game(number, ended=datetime(2025, 3, number, 12, tzinfo=UTC))
        | {"pgn": pgn, "time_control": "600+5"}
        for number, pgn in ((TIMED_GAME, TIMED), (UNTIMED_GAME, UNTIMED))
    ]
    GameStore(Path(config_data["data_dir"])).add(
        Game.model_validate(game.model_dump() | {"analysis": analysed})
        for game in select_games(entries, USERNAME).games
    )
    return str(serve().base_url).rstrip("/")


def review(page: sync_api.Page, address: str, number: int) -> sync_api.Page:
    uuid = archive_game(number)["uuid"]
    page.goto(f"{address}/#games/{uuid}")
    sync_api.expect(moves_of(page).first).to_be_visible()
    return page


def moves_of(page: sync_api.Page) -> sync_api.Locator:
    """The buttons of the moves of the game, without the one of the start position."""
    return page.locator(".game-moves .moves li:not(.line-start) button")


def test_a_move_with_a_clock_shows_the_time_left_and_the_time_it_took(address, page):
    review(page, address, TIMED_GAME)

    sync_api.expect(page.locator(".game-moves .move-time")).to_have_text(
        ["9:50 · 0 s", "9:55 · 0 s", "9:45 · 10 s", "9:58 · 2 s"]
    )


def test_the_name_of_a_timed_move_tells_its_time(address, page):
    review(page, address, TIMED_GAME)

    sync_api.expect(moves_of(page).nth(2)).to_have_attribute(
        "aria-label", "2.Nf3, zostało 9:45, ruch 10 s, dobry"
    )


def test_a_game_without_clocks_shows_no_time(address, page):
    review(page, address, UNTIMED_GAME)

    sync_api.expect(moves_of(page)).to_have_text(MOVES)
    sync_api.expect(page.locator(".game-moves .move-time")).to_have_count(0)
    sync_api.expect(moves_of(page).nth(2)).to_have_attribute(
        "aria-label", "2.Nf3, dobry"
    )


def test_the_time_does_not_change_the_moves_or_the_way_through_them(address, page):
    review(page, address, TIMED_GAME)

    moves_of(page).nth(2).click()

    sync_api.expect(moves_of(page).nth(2)).to_have_attribute("aria-current", "step")
    sync_api.expect(page.locator(".game-moves [aria-current=step]")).to_have_count(1)
    sync_api.expect(moves_of(page).nth(2).locator(".move-category")).to_have_count(1)
    assert [text.split("\n")[0] for text in moves_of(page).all_inner_texts()] == MOVES


@pytest.mark.parametrize(
    ("seconds", "text"),
    [
        (0, "0:00"),
        (5, "0:05"),
        (59.9, "0:59"),
        (60, "1:00"),
        (582, "9:42"),
        (599.9, "9:59"),
        (3599, "59:59"),
        (3600, "1:00:00"),
        (3723, "1:02:03"),
        (86400, "24:00:00"),
        (-3, "0:00"),
    ],
)
def test_a_clock_is_written_in_whole_seconds_without_rounding_up(
    address, page, seconds, text
):
    assert formatted(page, address, "formatClock", seconds) == text


@pytest.mark.parametrize(
    ("seconds", "text"),
    [
        (0, "0 s"),
        (0.4, "0 s"),
        (12, "12 s"),
        (11.6, "12 s"),
        (59.4, "59 s"),
        (59.6, "1:00"),
        (65, "1:05"),
        (600, "10:00"),
        (3723, "1:02:03"),
    ],
)
def test_the_time_of_a_move_is_in_seconds_and_from_a_minute_in_minutes(
    address, page, seconds, text
):
    assert formatted(page, address, "formatMoveTime", seconds) == text


@pytest.mark.parametrize(
    ("clock", "spent", "text"),
    [
        (582, 12, "9:42 · 12 s"),
        (582, 65, "9:42 · 1:05"),
        (582, None, "9:42"),
        (None, 12, "12 s"),
        (None, None, ""),
    ],
)
def test_a_move_shows_the_parts_of_its_time_that_it_has(
    address, page, clock, spent, text
):
    assert formatted(page, address, "formatMoveClock", clock, spent) == text


def formatted(page: sync_api.Page, address: str, function: str, *arguments) -> str:
    """What `function` of the module of the clocks' text gives for `arguments`."""
    page.goto(f"{address}/")
    return page.evaluate(
        """async ([name, values]) => {
            const module = await import("/static/clock_format.js")
            return module[name](...values)
        }""",
        [function, list(arguments)],
    )

"""The chart of the time that the moves of a game took (games specification 4.11), in
Chromium against the served application.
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

# 600+5, the user plays White. A move costs the clock after the player's previous move,
# minus the clock after it, plus 5, and a player's first move costs 0 (worked out by
# hand as in the specification): in TIMED the moves took 0, 0, 590-585+5 = 10 and
# 595-598+5 = 2 seconds.
TIMED = (
    "1. e4 {[%clk 0:09:50]} e5 {[%clk 0:09:55]} "
    "2. Nf3 {[%clk 0:09:45]} Nc6 {[%clk 0:09:58]} *"
)
# In LONG the third move took 590-295+5 = 300 seconds and the fourth 595-598+5 = 2.
LONG = (
    "1. e4 {[%clk 0:09:50]} e5 {[%clk 0:09:55]} "
    "2. Nf3 {[%clk 0:04:55]} Nc6 {[%clk 0:09:58]} *"
)
UNTIMED = "1. e4 e5 2. Nf3 Nc6 *"
TIMED_GAME, UNTIMED_GAME, LONG_GAME = 1, 2, 3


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
    """The application that holds two games with clocks and one without, all analysed."""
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
        for number, pgn in (
            (TIMED_GAME, TIMED),
            (UNTIMED_GAME, UNTIMED),
            (LONG_GAME, LONG),
        )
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


def points_of(page: sync_api.Page) -> sync_api.Locator:
    return page.locator(".time-chart .point")


def height_of(page: sync_api.Page, ply: int) -> float:
    """How far above the base line of the chart the mark of a move is, on the screen."""
    base = page.locator(".time-chart .axis-base").bounding_box()
    mark = page.locator(f".time-chart .point[data-ply='{ply}'] .marker").bounding_box()
    return base["y"] - (mark["y"] + mark["height"] / 2)


def test_a_game_with_clocks_has_a_mark_for_each_move_with_its_time(address, page):
    review(page, address, TIMED_GAME)

    sync_api.expect(points_of(page)).to_have_count(4)
    assert [p.get_attribute("data-seconds") for p in points_of(page).all()] == [
        "0",
        "0",
        "10",
        "2",
    ]
    labels = [point.get_attribute("aria-label") for point in points_of(page).all()]
    assert labels == [
        "1.e4, Ty, ruch 0 s",
        "1...e5, przeciwnik, ruch 0 s",
        "2.Nf3, Ty, ruch 10 s",
        "2...Nc6, przeciwnik, ruch 2 s",
    ]


def test_the_marks_are_in_two_series_of_the_user_and_of_the_opponent(address, page):
    review(page, address, TIMED_GAME)

    own = [
        p.get_attribute("data-ply")
        for p in page.locator(".time-chart .point.own").all()
    ]
    other = [
        p.get_attribute("data-ply")
        for p in page.locator(".time-chart .point.opponent").all()
    ]
    assert own == ["1", "3"]
    assert other == ["2", "4"]


def test_a_longer_time_is_higher_but_does_not_flatten_the_others(address, page):
    review(page, address, LONG_GAME)

    sync_api.expect(points_of(page)).to_have_count(4)
    # The axis ends at 300 s, the longest move, and goes by the square root of the
    # seconds: the move of 2 s stands at sqrt(2/300) of the height of the move of 300 s.
    longest, short = height_of(page, 3), height_of(page, 4)
    assert short / longest == pytest.approx((2 / 300) ** 0.5, abs=0.01)
    assert short > 5


def test_a_mark_is_pointed_at_to_read_its_move_and_time(address, page):
    review(page, address, TIMED_GAME)

    points_of(page).nth(2).hover()

    sync_api.expect(page.locator(".time-chart-readout")).to_have_text(
        "2.Nf3 · Ty · 10 s · zostało 9:45"
    )


def test_the_move_the_board_shows_is_marked_and_a_mark_goes_to_its_move(address, page):
    review(page, address, TIMED_GAME)
    current = page.locator(".time-chart .point[aria-current=step]")

    moves_of(page).nth(2).click()
    sync_api.expect(current).to_have_count(1)
    sync_api.expect(current).to_have_attribute("data-ply", "3")

    points_of(page).nth(3).click()
    sync_api.expect(current).to_have_attribute("data-ply", "4")
    sync_api.expect(moves_of(page).nth(3)).to_have_attribute("aria-current", "step")
    sync_api.expect(page.locator(".game-moves [aria-current=step]")).to_have_count(1)


def test_a_mark_is_used_with_the_keyboard(address, page):
    review(page, address, TIMED_GAME)

    points_of(page).nth(1).focus()
    page.keyboard.press("Enter")

    sync_api.expect(moves_of(page).nth(1)).to_have_attribute("aria-current", "step")
    sync_api.expect(points_of(page).nth(1)).to_be_focused()


def test_a_game_without_clocks_has_no_chart(address, page):
    review(page, address, UNTIMED_GAME)

    sync_api.expect(page.locator(".time-chart")).to_be_hidden()
    sync_api.expect(points_of(page)).to_have_count(0)


def test_the_chart_is_gone_after_a_game_with_clocks_gives_way_to_one_without(
    address, page
):
    review(page, address, TIMED_GAME)
    sync_api.expect(page.locator(".time-chart")).to_be_visible()

    review(page, address, UNTIMED_GAME)

    sync_api.expect(page.locator(".time-chart")).to_be_hidden()

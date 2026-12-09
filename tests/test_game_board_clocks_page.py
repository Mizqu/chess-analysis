"""The two clocks beside the board of a reviewed game (games specification 4.11), in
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

# 600+5. After the moves of White (e4, Nf3) his clock reads 9:50 and 9:45, after those
# of Black (e5, Nc6) the other one 9:55 and 9:58; before a player's first move he has
# the 10:00 of the time control. The clocks after 0 to 4 moves, worked out from this
# record by hand as (White, Black):
CLOCKS_AFTER = [
    ("10:00", "10:00"),
    ("9:50", "10:00"),
    ("9:50", "9:55"),
    ("9:45", "9:55"),
    ("9:45", "9:58"),
]
TIMED = (
    "1. e4 {[%clk 0:09:50]} e5 {[%clk 0:09:55]} "
    "2. Nf3 {[%clk 0:09:45]} Nc6 {[%clk 0:09:58]} *"
)
UNTIMED = "1. e4 e5 2. Nf3 Nc6 *"
WHITE_USER, BLACK_USER, UNTIMED_GAME, DAILY_GAME = 1, 2, 3, 4
# (number, color of the user, PGN, time control)
GAMES = [
    (WHITE_USER, "white", TIMED, "600+5"),
    (BLACK_USER, "black", TIMED, "600+5"),
    (UNTIMED_GAME, "white", UNTIMED, "600+5"),
    # Its time control gives the seconds for a move, not those each player starts with.
    (DAILY_GAME, "white", TIMED, "1/86400"),
]


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as playwright:
        chromium = playwright.chromium.launch()
        yield chromium
        chromium.close()


@pytest.fixture
def page(browser):
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    yield context.new_page()
    context.close()


@pytest.fixture
def address(serve, config_data) -> str:  # noqa: F811
    """The application that holds the games, all analysed."""
    analysed = {
        "state": "ready",
        "categories_version": CATEGORIES_VERSION,
        "depth": 16,
        "moves": [{"uci": "e2e4", "category": "good", "loss": 0, "clock": None}] * 4,
        "positions": [{"cp": 0, "mate": None, "best": None}] * 5,
    }
    entries = [
        archive_game(
            number,
            ended=datetime(2025, 3, number, 12, tzinfo=UTC),
            color=color,
        )
        | {"pgn": pgn, "time_control": time_control}
        for number, color, pgn, time_control in GAMES
    ]
    GameStore(Path(config_data["data_dir"])).add(
        Game.model_validate(game.model_dump() | {"analysis": analysed})
        for game in select_games(entries, USERNAME).games
    )
    return str(serve().base_url).rstrip("/")


def review(page: sync_api.Page, address: str, number: int, ply: int = 0):
    """The review of a game at `ply` moves, once its moves are listed."""
    uuid = archive_game(number)["uuid"]
    page.goto(f"{address}/#games/{uuid}")
    sync_api.expect(
        page.locator(".game-moves .moves li:not(.line-start) button")
    ).to_have_count(4)
    for _ in range(ply):
        page.keyboard.press("ArrowRight")


def clock(page: sync_api.Page, color: str) -> sync_api.Locator:
    return page.locator(f"[data-game-review] .board-clock.{color}")


def expect_clocks(page: sync_api.Page, white: str, black: str) -> None:
    sync_api.expect(clock(page, "white").locator(".value")).to_have_text(white)
    sync_api.expect(clock(page, "black").locator(".value")).to_have_text(black)


def test_the_start_position_shows_the_time_of_the_time_control_to_both(address, page):
    review(page, address, WHITE_USER)

    expect_clocks(page, *CLOCKS_AFTER[0])


@pytest.mark.parametrize("moves", range(1, 5))
def test_a_position_shows_the_clock_of_the_last_move_of_each_player(
    address, page, moves
):
    review(page, address, WHITE_USER, ply=moves)

    expect_clocks(page, *CLOCKS_AFTER[moves])


def test_going_back_shows_the_earlier_clocks_again(address, page):
    review(page, address, WHITE_USER, ply=4)

    page.keyboard.press("ArrowLeft")
    page.keyboard.press("ArrowLeft")

    expect_clocks(page, *CLOCKS_AFTER[2])


def test_the_clock_of_the_user_stands_at_the_bottom_of_the_board(address, page):
    review(page, address, WHITE_USER)

    board = page.locator("[data-game-review] .board-row")
    assert clock(page, "black").bounding_box()["y"] < board.bounding_box()["y"]
    assert clock(page, "white").bounding_box()["y"] > board.bounding_box()["y"]


def test_with_the_board_turned_the_clocks_change_places(address, page):
    review(page, address, BLACK_USER, ply=3)

    board = page.locator("[data-game-review] .board-row")
    assert clock(page, "white").bounding_box()["y"] < board.bounding_box()["y"]
    assert clock(page, "black").bounding_box()["y"] > board.bounding_box()["y"]
    expect_clocks(page, *CLOCKS_AFTER[3])


def test_a_game_without_clocks_shows_none(address, page):
    review(page, address, UNTIMED_GAME, ply=2)

    sync_api.expect(
        page.locator("[data-game-review] .board-clock:visible")
    ).to_have_count(0)


def test_a_time_control_without_a_starting_time_leaves_that_clock_empty(address, page):
    review(page, address, DAILY_GAME)
    sync_api.expect(
        page.locator("[data-game-review] .board-clock:visible")
    ).to_have_count(0)

    page.keyboard.press("ArrowRight")

    # White has moved: his clock is known, Black's starting time is not.
    sync_api.expect(clock(page, "white").locator(".value")).to_have_text("9:50")
    sync_api.expect(clock(page, "black")).to_be_hidden()


def test_a_position_outside_the_game_shows_no_clocks(address, page):
    review(page, address, WHITE_USER, ply=1)
    expect_clocks(page, *CLOCKS_AFTER[1])

    play_on_board(page, "d7", "d5")

    sync_api.expect(page.locator("[data-position]")).to_contain_text("Poza partią")
    sync_api.expect(
        page.locator("[data-game-review] .board-clock:visible")
    ).to_have_count(0)

    page.get_by_role("button", name="Wróć do partii").click()

    expect_clocks(page, *CLOCKS_AFTER[1])


def test_the_clocks_of_the_game_left_do_not_stay_for_the_next_one(address, page):
    review(page, address, WHITE_USER, ply=4)
    expect_clocks(page, *CLOCKS_AFTER[4])

    uuid = archive_game(UNTIMED_GAME)["uuid"]
    page.evaluate("uuid => { location.hash = `#games/${uuid}` }", uuid)

    sync_api.expect(
        page.locator("[data-game-review] .board-clock:visible")
    ).to_have_count(0)


def play_on_board(page: sync_api.Page, source: str, target: str) -> None:
    """Drags a piece from the square `source` to the square `target` of the board."""

    def centre(name: str) -> tuple[float, float]:
        box = page.locator(
            f"[data-game-review] rect[data-square={name}]"
        ).bounding_box()
        return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2

    page.mouse.move(*centre(source))
    page.mouse.down()
    page.mouse.move(*centre(target), steps=5)
    page.mouse.up()

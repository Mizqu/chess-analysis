"""The switch of the recalculation of the history on the page of games (game accuracy
specification 4.3, interface), in Chromium against the served application.
"""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from chess_com_substitute import USERNAME, archive_game
from playwright import sync_api
from served_app import serve  # noqa: F401  (the fixture)

from chess_analysis.game_collection.analyses import GameAnalysis
from chess_analysis.game_collection.games import select_games
from chess_analysis.game_collection.storage import GameStore

URL = "/api/settings/history-reanalysis"
PAUSED_LINE = "Przeliczanie historii wstrzymane, czeka "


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
def games_page(serve, page, config_data):  # noqa: F811
    """The page of games of an application that holds two shallow analyses, paused."""
    config_data["games"]["reanalyse_history"] = False
    shallow = GameAnalysis(state="ready", depth=8, categories_version=3)
    entries = [
        archive_game(number, ended=datetime(2026, 11, number, tzinfo=UTC))
        for number in (1, 2)
    ]
    GameStore(Path(config_data["data_dir"])).add(
        game.model_copy(update={"analysis": shallow})
        for game in select_games(entries, USERNAME).games
    )
    address = str(serve().base_url).rstrip("/")

    def open_page() -> sync_api.Page:
        page.goto(f"{address}/#games")
        return page

    return open_page


def state_of(page: sync_api.Page) -> sync_api.Locator:
    return page.locator("#history-reanalysis [data-state]")


def switch_of(page: sync_api.Page) -> sync_api.Locator:
    return page.locator("#history-reanalysis [name=enabled]")


def test_a_paused_recalculation_shows_the_switch_off_and_the_games_that_wait(games_page):
    page = games_page()

    sync_api.expect(state_of(page)).to_have_text(PAUSED_LINE + "2 partie")
    sync_api.expect(switch_of(page)).not_to_be_checked()
    sync_api.expect(switch_of(page)).to_be_enabled()


def answer_with(page: sync_api.Page, answers: list[dict]) -> list[dict]:
    """Answer the routes of the switch from `answers`, the last one for any later request.

    Returns the bodies of the requests that choose.
    """
    chosen: list[dict] = []

    def handle(route: sync_api.Route) -> None:
        if route.request.method == "PUT":
            chosen.append(json.loads(route.request.post_data))
        route.fulfill(
            content_type="application/json",
            body=json.dumps(answers.pop(0) if len(answers) > 1 else answers[0]),
        )

    page.route(f"**{URL}", handle)
    return chosen


@pytest.mark.parametrize(
    ("answer", "line"),
    [
        ({"enabled": False, "waiting": 1}, PAUSED_LINE + "1 partia"),
        ({"enabled": False, "waiting": 4}, PAUSED_LINE + "4 partie"),
        ({"enabled": False, "waiting": 12}, PAUSED_LINE + "12 partii"),
        ({"enabled": False, "waiting": 22}, PAUSED_LINE + "22 partie"),
        (
            {"enabled": False, "waiting": 0},
            "Przeliczanie historii wstrzymane, żadna partia nie czeka",
        ),
        ({"enabled": True, "waiting": 5}, "Przeliczanie trwa, zostało 5"),
    ],
)
def test_the_line_tells_what_the_server_says(games_page, page, answer, line):
    answer_with(page, [answer])

    games_page()

    sync_api.expect(state_of(page)).to_have_text(line)
    sync_api.expect(switch_of(page)).to_be_checked(checked=answer["enabled"])


def test_a_recalculation_with_nothing_waiting_says_nothing(games_page, page):
    answer_with(page, [{"enabled": True, "waiting": 0}])

    games_page()

    sync_api.expect(switch_of(page)).to_be_checked()
    sync_api.expect(state_of(page)).to_be_hidden()


def test_the_switch_sends_the_choice_and_shows_the_answer(games_page, page):
    chosen = answer_with(
        page,
        [{"enabled": True, "waiting": 3}, {"enabled": False, "waiting": 3}],
    )
    games_page()
    sync_api.expect(state_of(page)).to_have_text("Przeliczanie trwa, zostało 3")

    switch_of(page).click()

    sync_api.expect(state_of(page)).to_have_text(PAUSED_LINE + "3 partie")
    sync_api.expect(switch_of(page)).not_to_be_checked()
    assert chosen == [{"enabled": False}]


def test_a_choice_that_is_refused_is_told_and_the_switch_goes_back(games_page, page):
    games_page()
    sync_api.expect(state_of(page)).to_have_text(PAUSED_LINE + "2 partie")
    page.route(
        f"**{URL}",
        lambda route: route.fulfill(
            status=500, content_type="application/json", body='{"detail": "Plik jest zajęty"}'
        )
        if route.request.method == "PUT"
        else route.continue_(),
    )

    switch_of(page).click()

    sync_api.expect(page.locator("#history-reanalysis [data-problem]")).to_contain_text(
        "Plik jest zajęty"
    )
    sync_api.expect(switch_of(page)).not_to_be_checked()
    sync_api.expect(switch_of(page)).to_be_enabled()

"""The settings that the user chose last: of the engine (games specification 4.7, 6.1)
and of the range of the position search (position games specification 4.3, 6.1, 6.3).
"""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
import uvicorn
from chess_com_substitute import USERNAME, ChessComSubstitute, archive_game
from fastapi import FastAPI
from fastapi.testclient import TestClient
from served_app import wait_for

from chess_analysis.__main__ import main
from chess_analysis.config import load_config
from chess_analysis.game_collection.analyses import GameAnalysis
from chess_analysis.game_collection.games import select_games
from chess_analysis.game_collection.storage import GameStore
from chess_analysis.move_classification import CATEGORIES_VERSION
from chess_analysis.repertoire.storage import DataFileError
from chess_analysis.settings import (
    EngineSettings,
    HistoryReanalysisSettings,
    PositionSearchSettings,
    SettingsStore,
)
from chess_analysis.web.app import create_app
from chess_analysis.web.settings import settings_router

OWN_ADDRESS = "http://127.0.0.1:8765"


@pytest.fixture
def start_app(config_data, write_config):
    """A client of an application started on the data directory of the test."""
    config_data["engine"] |= {"analysis_lines": 4, "analysis_depth": 22}
    config_data["position_search"] = {"days": 21, "max_move": 12}
    config_data["games"]["reanalyse_history"] = False

    def start() -> TestClient:
        app = create_app(load_config(write_config(config_data)))
        return TestClient(app, base_url=OWN_ADDRESS)

    return start


@pytest.fixture
def stored(tmp_path) -> Path:
    """The settings file of the test, with its directory."""
    path = tmp_path / "data" / "settings.json"
    path.parent.mkdir(parents=True)
    return path


def shown(client: TestClient) -> dict:
    response = client.get("/api/settings/engine")
    assert response.status_code == 200, response.text
    return response.json()


def choose(client: TestClient, lines: int, depth: int) -> None:
    response = client.put("/api/settings/engine", json={"lines": lines, "depth": depth})
    assert response.status_code == 200, response.text


def test_before_the_user_chooses_the_configured_values_apply(start_app):
    assert shown(start_app()) == {"lines": 4, "depth": 22}


@pytest.mark.parametrize(
    "choice",
    [
        {"lines": 1, "depth": 8},
        {"lines": 10, "depth": 30},
        # No limit.
        {"lines": 2, "depth": 0},
    ],
)
def test_the_latest_choice_is_there_after_a_restart(start_app, choice):
    before = start_app()
    choose(before, 5, 12)

    response = before.put("/api/settings/engine", json=choice)

    assert (response.status_code, response.json()) == (200, choice)
    assert shown(before) == choice
    assert shown(start_app()) == choice


@pytest.mark.parametrize(
    "refused",
    [
        {"lines": 0, "depth": 20},
        {"lines": 11, "depth": 20},
        {"lines": 3, "depth": 7},
        {"lines": 3, "depth": 31},
        {"lines": 3, "depth": -1},
        {"lines": 3, "depth": False},
        {"lines": True, "depth": 20},
        {"lines": "3", "depth": 20},
        {"lines": 3, "depth": None},
        {"lines": 3},
        {"depth": 20},
        {"lines": 3, "depth": 20, "threads": 4},
    ],
)
def test_a_choice_out_of_range_is_refused(start_app, refused):
    client = start_app()
    choose(client, 2, 18)

    assert client.put("/api/settings/engine", json=refused).status_code == 422

    assert shown(client) == {"lines": 2, "depth": 18}


def test_only_the_latest_choice_is_kept(start_app, stored):
    client = start_app()
    choose(client, 2, 18)
    choose(client, 5, 18)

    assert json.loads(stored.read_text(encoding="utf-8")) == {
        "schema_version": 3,
        "engine": {"lines": 5, "depth": 18},
        "position_search": None,
        "history_reanalysis": None,
    }


def test_an_unreadable_file_is_reported_until_the_next_choice_replaces_it(start_app, stored):
    stored.write_text("not JSON", encoding="utf-8")
    client = start_app()

    response = client.get("/api/settings/engine")

    assert response.status_code == 500
    assert "settings.json" in response.json()["detail"]

    choose(client, 2, 18)

    assert shown(client) == {"lines": 2, "depth": 18}


@pytest.mark.parametrize(
    "content",
    [
        '{"schema_version": 4, "engine": {"lines": 2, "depth": 18}}',
        '{"engine": {"lines": 2, "depth": 18}}',
    ],
)
def test_the_application_does_not_start_on_an_unknown_schema_version(
    start_app, stored, content
):
    stored.write_text(content, encoding="utf-8")

    with pytest.raises(DataFileError, match="settings.json"):
        start_app()


def test_the_start_command_names_the_file_of_an_unknown_schema_version(
    monkeypatch, config_data, write_config, stored
):
    monkeypatch.setattr(uvicorn, "run", lambda *args, **options: pytest.fail("started"))
    stored.write_text('{"schema_version": 4}', encoding="utf-8")

    # A message in place of a traceback.
    with pytest.raises(SystemExit, match="settings.json"):
        main(["--config", str(write_config(config_data))])


def shown_range(client: TestClient) -> dict:
    response = client.get("/api/settings/position-search")
    assert response.status_code == 200, response.text
    return response.json()


def choose_range(client: TestClient, days: int, max_move: int) -> None:
    response = client.put(
        "/api/settings/position-search", json={"days": days, "max_move": max_move}
    )
    assert response.status_code == 200, response.text


def test_before_the_user_chooses_the_configured_range_applies(start_app):
    assert shown_range(start_app()) == {"days": 21, "max_move": 12}


@pytest.mark.parametrize(
    "choice", [{"days": 1, "max_move": 1}, {"days": 90, "max_move": 20}]
)
def test_the_latest_range_is_there_after_a_restart(start_app, choice):
    before = start_app()
    choose_range(before, 45, 8)

    response = before.put("/api/settings/position-search", json=choice)

    assert (response.status_code, response.json()) == (200, choice)
    assert shown_range(before) == choice
    assert shown_range(start_app()) == choice


@pytest.mark.parametrize(
    "refused",
    [
        {"days": 0, "max_move": 10},
        {"days": 91, "max_move": 10},
        {"days": 30, "max_move": 0},
        {"days": 30, "max_move": 21},
        {"days": "30", "max_move": 10},
        {"days": 30.5, "max_move": 10},
        {"days": True, "max_move": 10},
        {"days": 30, "max_move": None},
        {"days": 30},
        {"max_move": 10},
        {"days": 30, "max_move": 10, "color": "white"},
    ],
)
def test_a_range_out_of_bounds_is_refused(start_app, refused):
    client = start_app()
    choose_range(client, 45, 8)

    assert client.put("/api/settings/position-search", json=refused).status_code == 422

    assert shown_range(client) == {"days": 45, "max_move": 8}


def test_each_choice_keeps_the_other(start_app, stored):
    client = start_app()
    choose(client, 2, 18)
    choose_range(client, 45, 8)
    choose(client, 5, 18)

    assert json.loads(stored.read_text(encoding="utf-8")) == {
        "schema_version": 3,
        "engine": {"lines": 5, "depth": 18},
        "position_search": {"days": 45, "max_move": 8},
        "history_reanalysis": None,
    }
    restarted = start_app()
    assert shown(restarted) == {"lines": 5, "depth": 18}
    assert shown_range(restarted) == {"days": 45, "max_move": 8}


def test_a_file_of_version_1_gives_the_engine_choice_and_the_configured_range(
    start_app, stored
):
    first = '{"schema_version": 1, "engine": {"lines": 2, "depth": 18}}'
    stored.write_text(first, encoding="utf-8")

    client = start_app()

    assert shown(client) == {"lines": 2, "depth": 18}
    assert shown_range(client) == {"days": 21, "max_move": 12}
    assert stored.read_text(encoding="utf-8") == first

    choose_range(client, 45, 8)

    assert json.loads(stored.read_text(encoding="utf-8")) == {
        "schema_version": 3,
        "engine": {"lines": 2, "depth": 18},
        "position_search": {"days": 45, "max_move": 8},
        "history_reanalysis": None,
    }


@pytest.mark.parametrize(
    ("content", "engine", "position_search"),
    [
        (
            {"schema_version": 2, "position_search": {"days": 45, "max_move": 8}},
            {"lines": 4, "depth": 22},
            {"days": 45, "max_move": 8},
        ),
        (
            {"schema_version": 2, "engine": {"lines": 2, "depth": 18}},
            {"lines": 2, "depth": 18},
            {"days": 21, "max_move": 12},
        ),
        ({"schema_version": 2}, {"lines": 4, "depth": 22}, {"days": 21, "max_move": 12}),
    ],
)
def test_each_part_of_the_file_is_optional(
    start_app, stored, content, engine, position_search
):
    stored.write_text(json.dumps(content), encoding="utf-8")

    client = start_app()

    assert (shown(client), shown_range(client)) == (engine, position_search)


def test_an_unreadable_file_gives_no_range_until_the_next_choice_replaces_it(
    start_app, stored
):
    stored.write_text("not JSON", encoding="utf-8")
    client = start_app()

    response = client.get("/api/settings/position-search")

    assert response.status_code == 500
    assert "settings.json" in response.json()["detail"]

    choose_range(client, 45, 8)

    assert shown_range(client) == {"days": 45, "max_move": 8}
    assert shown(client) == {"lines": 4, "depth": 22}


@pytest.fixture
def ordering(tmp_path):
    """A client of the settings routes, and the days in force at each check they order."""
    store = SettingsStore(
        tmp_path / "data",
        engine=EngineSettings(lines=3, depth=20),
        position_search=PositionSearchSettings(days=21, max_move=12),
        history_reanalysis=HistoryReanalysisSettings(enabled=True),
    )
    checks: list[int] = []
    app = FastAPI()
    app.include_router(
        settings_router(
            store,
            on_search_days_change=lambda: checks.append(store.position_search().days),
            history_waiting=lambda: 0,
            on_history_reanalysis_enabled=lambda: None,
        )
    )
    return TestClient(app), checks


def test_a_change_of_the_days_orders_a_check_once_it_is_kept(ordering):
    client, checks = ordering

    for days, max_move in [(21, 8), (45, 8), (45, 12), (7, 12)]:
        choose_range(client, days, max_move)

    # Each check finds the new range already kept.
    assert checks == [45, 7]


def test_a_choice_of_the_engine_or_a_refused_range_orders_no_check(ordering):
    client, checks = ordering

    choose(client, 2, 18)
    refused = client.put("/api/settings/position-search", json={"days": 91, "max_move": 12})

    assert (refused.status_code, checks) == (422, [])


def test_a_range_that_replaces_an_unreadable_file_orders_a_check(ordering, stored):
    client, checks = ordering
    stored.write_text("not JSON", encoding="utf-8")

    choose_range(client, 21, 12)

    assert checks == [21]


def test_the_running_application_fetches_the_months_that_more_days_reach(
    config_data, write_config
):
    config_data["position_search"] = {"days": 1, "max_move": 12}
    substitute = ChessComSubstitute()
    app = create_app(
        load_config(write_config(config_data)),
        chess_com_transport=httpx.MockTransport(substitute),
    )
    farthest = f"{datetime.now(UTC) - timedelta(days=90):%Y-%m}"

    with TestClient(app, base_url=OWN_ADDRESS) as client:
        wait_for(lambda: client.get("/api/games").json()["sync"]["checked_at"] is not None)
        assert farthest not in substitute.asked_months()

        choose_range(client, 90, 12)

        # The next check by itself would be 20 s away, longer than this waits.
        wait_for(lambda: farthest in substitute.asked_months())


# The recalculation of the history of games (game accuracy specification 4.3).


def shown_history(client: TestClient) -> dict:
    response = client.get("/api/settings/history-reanalysis")
    assert response.status_code == 200, response.text
    return response.json()


def choose_history(client: TestClient, enabled: bool) -> dict:
    response = client.put("/api/settings/history-reanalysis", json={"enabled": enabled})
    assert response.status_code == 200, response.text
    return response.json()


def test_before_the_user_chooses_the_configured_recalculation_applies(
    start_app, config_data, write_config
):
    assert shown_history(start_app()) == {"enabled": False, "waiting": 0}

    config_data["games"]["reanalyse_history"] = True
    restarted = TestClient(
        create_app(load_config(write_config(config_data))), base_url=OWN_ADDRESS
    )

    assert shown_history(restarted) == {"enabled": True, "waiting": 0}


@pytest.mark.parametrize("enabled", [True, False])
def test_the_latest_choice_of_the_recalculation_is_there_after_a_restart(start_app, enabled):
    before = start_app()
    choose_history(before, not enabled)

    assert choose_history(before, enabled) == {"enabled": enabled, "waiting": 0}

    assert shown_history(before)["enabled"] is enabled
    # The configuration says the opposite, and the choice outlives the restart.
    assert shown_history(start_app())["enabled"] is enabled


@pytest.mark.parametrize(
    "refused",
    [{}, {"enabled": 1}, {"enabled": "true"}, {"enabled": None}, {"enabled": True, "x": 1}],
)
def test_a_choice_of_the_recalculation_that_is_no_boolean_is_refused(start_app, refused):
    client = start_app()
    choose_history(client, True)

    assert client.put("/api/settings/history-reanalysis", json=refused).status_code == 422

    assert shown_history(client)["enabled"] is True


def test_the_choice_of_the_recalculation_keeps_the_other_settings(start_app, stored):
    client = start_app()
    choose(client, 2, 18)
    choose_range(client, 45, 8)
    choose_history(client, True)

    assert json.loads(stored.read_text(encoding="utf-8")) == {
        "schema_version": 3,
        "engine": {"lines": 2, "depth": 18},
        "position_search": {"days": 45, "max_move": 8},
        "history_reanalysis": {"enabled": True},
    }


@pytest.mark.parametrize(
    "content",
    [
        {
            "schema_version": 1,
            "engine": {"lines": 2, "depth": 18},
        },
        {
            "schema_version": 2,
            "engine": {"lines": 2, "depth": 18},
            "position_search": {"days": 45, "max_move": 8},
        },
    ],
)
def test_a_file_of_an_earlier_version_keeps_its_settings_and_gets_the_configured_recalculation(
    start_app, stored, content
):
    stored.write_text(json.dumps(content), encoding="utf-8")

    client = start_app()

    assert shown(client) == {"lines": 2, "depth": 18}
    assert shown_history(client)["enabled"] is False
    assert shown_range(client) == content.get("position_search", {"days": 21, "max_move": 12})

    choose_history(client, True)

    assert json.loads(stored.read_text(encoding="utf-8")) == {
        "history_reanalysis": {"enabled": True},
        "schema_version": 3,
        "position_search": content.get("position_search"),
        "engine": {"lines": 2, "depth": 18},
    }


def test_an_unreadable_file_gives_no_recalculation_choice_until_the_next_one_replaces_it(
    start_app, stored
):
    stored.write_text("not JSON", encoding="utf-8")
    client = start_app()

    response = client.get("/api/settings/history-reanalysis")

    assert response.status_code == 500
    assert "settings.json" in response.json()["detail"]

    assert choose_history(client, True)["enabled"] is True


def test_turning_the_recalculation_on_wakes_the_queue_and_turning_it_off_does_not(tmp_path):
    store = SettingsStore(
        tmp_path / "data",
        engine=EngineSettings(lines=3, depth=20),
        position_search=PositionSearchSettings(days=21, max_move=12),
        history_reanalysis=HistoryReanalysisSettings(enabled=False),
    )
    wakes: list[bool] = []
    app = FastAPI()
    app.include_router(
        settings_router(
            store,
            on_search_days_change=lambda: None,
            history_waiting=lambda: 7,
            on_history_reanalysis_enabled=lambda: wakes.append(
                store.history_reanalysis().enabled
            ),
        )
    )
    client = TestClient(app)

    assert choose_history(client, False) == {"enabled": False, "waiting": 7}
    assert wakes == []

    assert choose_history(client, True) == {"enabled": True, "waiting": 7}
    # The wake finds the choice already kept.
    assert wakes == [True]


def test_the_games_that_wait_for_a_recalculation_are_counted_whether_or_not_it_is_paused(
    start_app, config_data
):
    shallow = GameAnalysis(state="ready", depth=8, categories_version=CATEGORIES_VERSION)
    current = shallow.model_copy(update={"depth": config_data["games"]["analysis_depth"]})
    earlier = current.model_copy(update={"categories_version": CATEGORIES_VERSION - 1})
    entries = [
        archive_game(number, ended=datetime(2026, 11, number, tzinfo=UTC))
        for number in range(1, 6)
    ]
    games = select_games(entries, USERNAME).games
    # Games 1 and 2 wait, 3 is up to date, 4 has no analysis and 5 was skipped.
    analyses = [shallow, earlier, current, None, GameAnalysis(state="skipped")]
    GameStore(Path(config_data["data_dir"])).add(
        game.model_copy(update={"analysis": analysis})
        for game, analysis in zip(games, analyses, strict=True)
    )
    client = start_app()

    assert shown_history(client) == {"enabled": False, "waiting": 2}
    assert choose_history(client, True) == {"enabled": True, "waiting": 2}

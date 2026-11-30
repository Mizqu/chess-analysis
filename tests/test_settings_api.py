"""The engine settings that the user chose last (games specification 4.7, 6.1)."""

import json
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient

from chess_analysis.__main__ import main
from chess_analysis.config import load_config
from chess_analysis.repertoire.storage import DataFileError
from chess_analysis.web.app import create_app

OWN_ADDRESS = "http://127.0.0.1:8765"


@pytest.fixture
def start_app(config_data, write_config):
    """A client of an application started on the data directory of the test."""
    config_data["engine"] |= {"analysis_lines": 4, "analysis_depth": 22}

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
        "schema_version": 1,
        "engine": {"lines": 5, "depth": 18},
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
        '{"schema_version": 2, "engine": {"lines": 2, "depth": 18}}',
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
    stored.write_text('{"schema_version": 2}', encoding="utf-8")

    # A message in place of a traceback.
    with pytest.raises(SystemExit, match="settings.json"):
        main(["--config", str(write_config(config_data))])

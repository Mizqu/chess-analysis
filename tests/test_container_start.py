"""What the container's start script refuses (docker/start.py).

compose.yaml hands the script the data directory it mounts, the port it publishes and
whether the Lichess token had a value; the script compares them with config.yaml.
"""

import importlib.util
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).parent.parent / "docker" / "start.py"


@pytest.fixture(scope="module")
def start():
    spec = importlib.util.spec_from_file_location("container_start", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def compose(monkeypatch):
    """The environment that compose.yaml gives a container started as written."""
    monkeypatch.setenv("HOST_DATA_DIR", "D:/chess_analysis_data")
    monkeypatch.setenv("HOST_PORT", "8765")
    monkeypatch.setenv("LICHESS_TOKEN_GIVEN", "yes")
    return monkeypatch


def test_the_matching_settings_start(start, compose):
    start._require_compose_settings("D:/chess_analysis_data", 8765)


@pytest.mark.parametrize(
    "written",
    [
        pytest.param("D:\\chess_analysis_data", id="backslashes"),
        pytest.param("d:/Chess_Analysis_Data/", id="letter case and a trailing slash"),
        pytest.param("D:/other/../chess_analysis_data", id="a parent directory"),
    ],
)
def test_the_same_directory_written_another_way_starts(written, start, compose):
    start._require_compose_settings(written, 8765)


@pytest.mark.parametrize(
    "written",
    [
        pytest.param("D:/chess_analysis_data_new", id="another directory"),
        pytest.param("E:/chess_analysis_data", id="another drive"),
        pytest.param("D:/chess_analysis_data/games", id="a directory inside"),
    ],
)
def test_another_data_directory_stops_the_start(written, start, compose):
    with pytest.raises(SystemExit, match="data_dir"):
        start._require_compose_settings(written, 8765)


def test_another_port_stops_the_start(start, compose):
    with pytest.raises(SystemExit, match="server.port"):
        start._require_compose_settings("D:/chess_analysis_data", 8766)


def test_a_missing_token_stops_the_start(start, compose):
    compose.setenv("LICHESS_TOKEN_GIVEN", "")

    with pytest.raises(SystemExit, match="LICHESS_TOKEN"):
        start._require_compose_settings("D:/chess_analysis_data", 8765)


@pytest.mark.parametrize("name", ["HOST_DATA_DIR", "HOST_PORT", "LICHESS_TOKEN_GIVEN"])
def test_a_container_started_without_compose_stops(name, start, compose):
    compose.delenv(name)

    with pytest.raises(SystemExit, match=name):
        start._require_compose_settings("D:/chess_analysis_data", 8765)

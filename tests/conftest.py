import json
from pathlib import Path

import chess.engine
import httpx
import pytest
import yaml

from chess_analysis.chess_com import ChessCom

EXPLORER_FIXTURES = Path(__file__).parent / "fixtures" / "explorer"


@pytest.fixture
def explorer_fixture():
    """A response captured from the explorer, by the name of its file."""

    def load(name: str) -> dict:
        return json.loads((EXPLORER_FIXTURES / f"{name}.json").read_text(encoding="utf-8"))

    return load


@pytest.fixture(autouse=True)
def no_real_chess_com(monkeypatch) -> None:
    """An application that a test starts finds no chess.com, unless the test brings one."""
    create = ChessCom.__init__

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("the tests need no network", request=request)

    def create_cut_off(client: ChessCom, settings, *, transport=None, **options) -> None:
        create(client, settings, transport=transport or httpx.MockTransport(refuse), **options)

    monkeypatch.setattr(ChessCom, "__init__", create_cut_off)


@pytest.fixture(autouse=True)
def no_real_lichess_token(monkeypatch) -> None:
    """An application that a test starts asks the real explorer nothing.

    Without a token it asks no question; a test that wants an explorer brings its
    transport and sets a token of its own.
    """
    monkeypatch.delenv("LICHESS_TOKEN", raising=False)


@pytest.fixture
def config_data(tmp_path: Path) -> dict:
    """A valid configuration; a negative test changes one thing in it."""
    engine = tmp_path / "stockfish.exe"
    engine.write_bytes(b"")
    return {
        "server": {"port": 8765},
        "data_dir": str(tmp_path / "data"),
        "engine": {
            "path": str(engine),
            "live": {"threads": 4, "hash_mb": 512},
            "background": {"threads": 4, "hash_mb": 512, "processes": 1},
            "build_depth": 20,
            "analysis_depth": 20,
            "analysis_lines": 3,
            "prepare_games_in_progress": True,
        },
        "explorer": {
            "url": "https://explorer.lichess.org",
            "ratings": [1200, 1400],
            "speeds": ["blitz", "rapid"],
            "request_interval_seconds": 2.5,
        },
        "repertoire": {
            "variant_count": 5,
            "split_move": 5,
            "min_move": 6,
            "target_move": 10,
            "min_branch_share": 0.05,
            "min_path_share": 0.01,
            "min_own_move_share": 0.05,
            "max_own_move_loss": 0.03,
            "min_mistake_share": 0.03,
            "opponent_mistake_loss": 0.05,
            "min_move_games": 100,
            "min_position_games": 50,
        },
        "catalog": {"position_move": 8, "min_own_games": 3},
        "classification": {
            "excellent_max_loss": 0.02,
            "great_min_gap": 0.10,
            "brilliant_min_sacrifice": 2,
            "brilliant_min_result": 0.50,
            "brilliant_max_alternative": 0.90,
            "good_max_loss": 0.05,
            "inaccuracy_max_loss": 0.10,
            "mistake_max_loss": 0.20,
            "material_loss_points": 2,
            "miss_material_gain": 3,
            "material_horizon_plies": 6,
            "min_depth": 14,
            "book_min_games": 20,
        },
        "openings": [
            {"id": "english", "name": "Partia angielska", "moves": ["c4"], "color": "white"},
            {"id": "caro-kann", "name": "Obrona Caro-Kann", "moves": ["e4", "c6"], "color": "black"},
        ],
        "assistant": {"model": "claude-sonnet-5-5"},
        "chess_com": {
            "username": "Test-Player",
            "user_agent": "chess-study-client",
            "poll_seconds": 20,
            "idle_poll_seconds": 300,
            "idle_after_minutes": 30,
        },
        "games": {"analysis_depth": 16, "reanalyse_history": True},
        "position_search": {"days": 30, "max_move": 15},
    }


@pytest.fixture
def write_config(tmp_path: Path):
    def write(data: object) -> Path:
        path = tmp_path / "config.yaml"
        path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
        return path

    return write


@pytest.fixture
def stockfish_path() -> Path:
    """The real Stockfish that tests marked `engine` use: `engine.path` of config.yaml.

    config.yaml is the local configuration of the machine, outside the repository
    (TESTING.md); no other value of it is used.
    """
    path = Path(__file__).resolve().parents[1] / "config.yaml"
    if not path.is_file():
        pytest.fail(f"Brak {path}: testy z markerem engine czytają z niego engine.path (TESTING.md)")
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    return Path(config["engine"]["path"])


@pytest.fixture
def engine_processes(monkeypatch) -> list[chess.engine.SimpleEngine]:
    """Every engine process started during the test, in start order."""
    started: list[chess.engine.SimpleEngine] = []
    popen_uci = chess.engine.SimpleEngine.popen_uci

    def record(*args, **options):
        process = popen_uci(*args, **options)
        started.append(process)
        return process

    monkeypatch.setattr(chess.engine.SimpleEngine, "popen_uci", record)
    return started

from pathlib import Path

import pytest
import yaml

from chess_analysis.config import ConfigError, load_config

REPOSITORY = Path(__file__).resolve().parents[1]

# Positions after the opening moves of the specification (chapter 1).
AFTER_C4 = "rnbqkbnr/pppppppp/8/8/2P5/8/PP1PPPPP/RNBQKBNR b KQkq - 0 1"
AFTER_E4_C6 = "rnbqkbnr/pp1ppppp/2p5/8/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"

# Every key of the specification, chapter 7.
REQUIRED_KEYS = """
server server.port data_dir
engine engine.path engine.live engine.live.threads engine.live.hash_mb
engine.background engine.background.threads engine.background.hash_mb
engine.background.processes engine.build_depth
engine.analysis_depth engine.analysis_lines engine.prepare_games_in_progress
explorer explorer.url explorer.ratings explorer.speeds explorer.request_interval_seconds
repertoire repertoire.variant_count repertoire.split_move repertoire.min_move
repertoire.target_move repertoire.min_branch_share repertoire.min_path_share
repertoire.min_own_move_share
repertoire.max_own_move_loss repertoire.min_mistake_share repertoire.opponent_mistake_loss
repertoire.min_move_games repertoire.min_position_games
catalog catalog.position_move catalog.min_own_games
classification classification.good_max_loss classification.inaccuracy_max_loss
classification.mistake_max_loss classification.material_loss_points
classification.miss_material_gain classification.material_horizon_plies
classification.min_depth classification.book_min_games
classification.excellent_max_loss classification.great_min_gap
classification.brilliant_min_sacrifice classification.brilliant_min_result
classification.brilliant_max_alternative
openings openings.0.id openings.0.name openings.0.moves openings.0.color
assistant assistant.model
chess_com chess_com.username chess_com.user_agent chess_com.poll_seconds
chess_com.idle_poll_seconds chess_com.idle_after_minutes
games games.analysis_depth games.reanalyse_history
position_search position_search.days position_search.max_move
""".split()


def locate(data: dict, key: str):
    """Return the container and the last step of a dotted configuration key."""
    *steps, last = [int(step) if step.isdigit() else step for step in key.split(".")]
    for step in steps:
        data = data[step]
    return data, last


def rejection(path: Path) -> str:
    with pytest.raises(ConfigError) as caught:
        load_config(path)
    return str(caught.value)


def test_valid_configuration_is_loaded(config_data, write_config):
    config = load_config(write_config(config_data))

    assert config.server.port == 8765
    assert config.data_dir == Path(config_data["data_dir"])
    assert config.engine.path == Path(config_data["engine"]["path"])
    assert config.explorer.ratings == [1200, 1400]
    assert config.repertoire.max_own_move_loss == 0.03
    assert config.chess_com.username == "Test-Player"
    assert [(o.id, o.color, o.position().fen()) for o in config.openings] == [
        ("english", "white", AFTER_C4),
        ("caro-kann", "black", AFTER_E4_C6),
    ]


def test_example_configuration_is_valid(config_data, write_config):
    data = yaml.safe_load((REPOSITORY / "config.example.yaml").read_text(encoding="utf-8"))
    # Its Stockfish is an example; the rest must be valid anywhere.
    data["engine"]["path"] = config_data["engine"]["path"]

    config = load_config(write_config(data))

    assert config.server.port == 8765
    # Game preparation specification 5.3.
    assert config.engine.prepare_games_in_progress is False
    # Game accuracy specification 4.3: the history is recalculated unless the user pauses it.
    assert config.games.reanalyse_history is True
    # The starting values of the specification, chapter 7.
    assert config.classification.model_dump() == {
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
    }
    assert config.catalog.model_dump() == {"position_move": 8, "min_own_games": 3}
    assert config.chess_com.username == "your-chess-com-name"
    assert (
        config.chess_com.poll_seconds,
        config.chess_com.idle_poll_seconds,
        config.chess_com.idle_after_minutes,
    ) == (20, 60, 30)
    assert config.games.analysis_depth == 16
    assert config.games.reanalyse_history is True
    assert config.position_search.model_dump() == {"days": 30, "max_move": 15}
    assert [(o.name, o.color, o.position().fen()) for o in config.openings] == [
        ("Partia angielska", "white", AFTER_C4),
        ("Obrona Caro-Kann", "black", AFTER_E4_C6),
    ]


@pytest.mark.parametrize("key", REQUIRED_KEYS)
def test_missing_key_is_named(key, config_data, write_config):
    container, last = locate(config_data, key)
    del container[last]

    assert f"  {key}: brak klucza" in rejection(write_config(config_data))


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("server", 8765),
        ("server.port", "8765"),
        ("server.port", 70000),
        ("data_dir", ""),
        ("data_dir", 5),
        ("engine.live", 4),
        ("engine.live.threads", 1.5),
        ("engine.live.threads", "4"),
        ("engine.live.hash_mb", 0),
        ("engine.background.threads", 0),
        ("engine.background.hash_mb", "512"),
        ("engine.background.processes", 0),
        ("engine.background.processes", "2"),
        ("engine.build_depth", True),
        ("engine.analysis_depth", 31),
        ("engine.analysis_lines", 11),
        ("engine.prepare_games_in_progress", "true"),
        ("engine.prepare_games_in_progress", 1),
        ("explorer.url", "explorer.lichess.org"),
        ("explorer.ratings", [1300]),
        ("explorer.ratings", []),
        ("explorer.speeds", "blitz"),
        ("explorer.request_interval_seconds", 0),
        ("explorer.request_interval_seconds", -2.5),
        ("explorer.request_interval_seconds", "2.5"),
        ("explorer.request_interval_seconds", float("inf")),
        ("repertoire.min_branch_share", 5),
        ("repertoire.min_path_share", -0.01),
        ("repertoire.max_own_move_loss", "0.03"),
        ("repertoire.min_move_games", None),
        ("catalog.position_move", 8.0),
        ("catalog.position_move", "8"),
        ("catalog.position_move", 0),
        ("catalog.min_own_games", 0),
        ("catalog.min_own_games", 2.5),
        ("catalog.min_own_games", "3"),
        ("classification.good_max_loss", -0.05),
        ("classification.inaccuracy_max_loss", "0.10"),
        ("classification.mistake_max_loss", 1.5),
        ("classification.material_loss_points", 0),
        ("classification.miss_material_gain", 2.5),
        ("classification.material_horizon_plies", 0),
        ("classification.min_depth", 0),
        ("classification.book_min_games", 0),
        ("classification.excellent_max_loss", -0.01),
        ("classification.excellent_max_loss", "0.02"),
        ("classification.great_min_gap", 1.5),
        ("classification.great_min_gap", None),
        ("classification.brilliant_min_sacrifice", 0),
        ("classification.brilliant_min_sacrifice", 2.5),
        ("classification.brilliant_min_result", 1.01),
        ("classification.brilliant_max_alternative", -0.9),
        ("openings", []),
        ("openings.0.id", "Partia angielska"),
        ("openings.0.name", ""),
        ("openings.0.moves", []),
        ("openings.0.moves", "c4"),
        ("openings.0.color", "green"),
        ("assistant.model", ""),
        ("chess_com.username", ""),
        ("chess_com.username", "two words"),
        ("chess_com.username", "someone/games"),
        ("chess_com.user_agent", ""),
        ("chess_com.user_agent", "klient szachów"),
        ("chess_com.user_agent", "client\r\nHost: elsewhere"),
        ("chess_com.poll_seconds", 0),
        ("chess_com.poll_seconds", "20"),
        ("chess_com.idle_poll_seconds", 2.5),
        ("chess_com.idle_after_minutes", -30),
        ("games.analysis_depth", 0),
        ("games.analysis_depth", 16.0),
        ("games.analysis_depth", "16"),
        ("games.reanalyse_history", "true"),
        ("games.reanalyse_history", 1),
        ("games.reanalyse_history", None),
        ("position_search.days", 0),
        ("position_search.days", 91),
        ("position_search.days", "30"),
        ("position_search.max_move", 0),
        ("position_search.max_move", 21),
        ("position_search.max_move", 15.0),
    ],
)
def test_wrong_value_names_the_key(key, value, config_data, write_config):
    container, last = locate(config_data, key)
    container[last] = value

    assert f"  {key}" in rejection(write_config(config_data))


@pytest.mark.parametrize(
    ("moves", "named_move"),
    [
        (["e5"], "'e5'"),
        (["e4", "e4"], "'e4' (półruch 2)"),
        (["e4", "xyz"], "'xyz'"),
        (["--"], "'--'"),
    ],
)
def test_illegal_opening_move_is_rejected(moves, named_move, config_data, write_config):
    config_data["openings"][1]["moves"] = moves

    message = rejection(write_config(config_data))

    assert "  openings.1.moves: " in message
    assert named_move in message


def test_unknown_key_is_named(config_data, write_config):
    config_data["engine"]["thread"] = 4

    assert "  engine.thread: nieznany klucz" in rejection(write_config(config_data))


@pytest.mark.parametrize("key", ["engine.threads", "engine.hash_mb"])
def test_a_setting_of_a_single_engine_process_is_unknown(key, config_data, write_config):
    container, last = locate(config_data, key)
    container[last] = 4

    assert f"  {key}: nieznany klucz" in rejection(write_config(config_data))


def test_repeated_opening_id_is_rejected(config_data, write_config):
    config_data["openings"][1]["id"] = "english"

    message = rejection(write_config(config_data))

    assert "  openings: " in message
    assert "'english'" in message


def test_minimum_line_longer_than_target_is_rejected(config_data, write_config):
    config_data["repertoire"]["min_move"] = 11

    message = rejection(write_config(config_data))

    assert "  repertoire: " in message
    assert "min_move" in message


@pytest.mark.parametrize("move", [6, 10], ids=["min_move", "target_move"])
def test_the_catalog_position_may_be_at_either_end_of_the_main_lines(
    move, config_data, write_config
):
    config_data["catalog"]["position_move"] = move

    assert load_config(write_config(config_data)).catalog.position_move == move


@pytest.mark.parametrize("move", [5, 11], ids=["before min_move", "after target_move"])
def test_a_catalog_position_outside_the_main_lines_is_rejected(
    move, config_data, write_config
):
    config_data["catalog"]["position_move"] = move

    message = rejection(write_config(config_data))

    assert "  catalog: " in message
    assert "position_move" in message


@pytest.mark.parametrize(("days", "max_move"), [(1, 1), (90, 20)])
def test_the_search_range_may_be_at_either_bound(days, max_move, config_data, write_config):
    config_data["position_search"] = {"days": days, "max_move": max_move}

    loaded = load_config(write_config(config_data)).position_search

    assert (loaded.days, loaded.max_move) == (days, max_move)


@pytest.mark.parametrize(
    ("key", "value"),
    [("excellent_max_loss", 0.06), ("good_max_loss", 0.11), ("mistake_max_loss", 0.09)],
)
def test_loss_thresholds_out_of_order_are_rejected(key, value, config_data, write_config):
    config_data["classification"][key] = value

    message = rejection(write_config(config_data))

    assert "  classification: " in message
    assert key in message


def test_an_excellent_move_may_lose_as_much_as_a_good_one(config_data, write_config):
    config_data["classification"]["excellent_max_loss"] = 0.05

    loaded = load_config(write_config(config_data))

    assert loaded.classification.excellent_max_loss == 0.05


def test_missing_engine_file_is_reported_with_its_path(tmp_path, config_data, write_config):
    absent = tmp_path / "absent-stockfish.exe"
    config_data["engine"]["path"] = str(absent)

    message = rejection(write_config(config_data))

    assert "  engine.path: " in message
    assert str(absent) in message


def test_missing_configuration_file_is_reported(tmp_path):
    absent = tmp_path / "absent.yaml"

    assert str(absent) in rejection(absent)


@pytest.mark.parametrize("content", [b"server: [", b"\xff\xfe\x00", b"", b"- a list\n"])
def test_unusable_file_content_is_reported(content, tmp_path):
    path = tmp_path / "broken.yaml"
    path.write_bytes(content)

    assert str(path) in rejection(path)

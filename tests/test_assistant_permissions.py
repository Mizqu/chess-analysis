"""What Claude may do and which account it works on."""

import asyncio
import json
import os
from pathlib import Path

import pytest
from chess_com_substitute import USERNAME, archive_game
from claude_substitute import (
    SUBSCRIPTION,
    CallTool,
    ClaudeSubstitute,
    answer,
    init,
    result,
    text,
)
from fastapi.testclient import TestClient
from mcp.client import Client
from repertoire_fakes import CARO_KANN
from repertoire_samples import repertoire, variant

from chess_analysis.config import load_config
from chess_analysis.game_collection.games import select_games
from chess_analysis.game_collection.storage import GameStore
from chess_analysis.repertoire.storage import RepertoireStore
from chess_analysis.web.app import create_app

OWN_ADDRESS = "http://127.0.0.1:8765"
START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
# The tools of every session (games specification 4.12).
COMMON_TOOLS = [
    "mcp__chess__get_study_context",
    "mcp__chess__get_game_context",
    "mcp__chess__analyze_position",
    "mcp__chess__opening_statistics",
    "mcp__chess__show_line",
]
# Of the chats: exactly these (position games specification 4.6).
ALLOWED_TOOLS = [*COMMON_TOOLS, "mcp__chess__find_position_games"]
# Of the catalog's chat, which has no game to tell of (position games specification 4.7).
CATALOG_TOOLS = [tool for tool in ALLOWED_TOOLS if tool != "mcp__chess__get_game_context"]
# Of the explanation of a plan and of a catalog description.
EXPLANATION_TOOLS = COMMON_TOOLS
DESCRIPTION_TOOLS = [*COMMON_TOOLS, "mcp__chess__record_catalog_description"]
# What starts each kind of session, and its tools.
SESSIONS = {
    "repertoire chat": ("/api/chat", {"message": "?", "fen": START}, ALLOWED_TOOLS),
    "game chat": (
        "/api/chat",
        {"message": "?", "fen": START, "game_id": archive_game(1)["uuid"]},
        ALLOWED_TOOLS,
    ),
    "catalog chat": (
        "/api/chat",
        {
            "message": "?",
            "fen": START,
            "opening_id": "caro-kann",
            "variant_id": "advance",
            "catalog": True,
        },
        CATALOG_TOOLS,
    ),
    "explanation": (
        "/api/openings/caro-kann/variants/advance/explanation",
        {"regenerate": False},
        EXPLANATION_TOOLS,
    ),
    "description": (
        "/api/catalog/caro-kann/variants/advance/description",
        {"regenerate": False},
        DESCRIPTION_TOOLS,
    ),
}


@pytest.fixture(autouse=True)
def environment(monkeypatch) -> dict:
    """A copy of the environment, so that the application's removals end with the test."""
    copy = dict(os.environ)
    monkeypatch.setattr(os, "environ", copy)
    return copy


@pytest.fixture
def start(config_data, write_config):
    running: list[TestClient] = []

    def run(claude: ClaudeSubstitute) -> TestClient:
        app = create_app(load_config(write_config(config_data)), claude_client=claude)
        client = TestClient(app, base_url=OWN_ADDRESS)
        client.__enter__()
        running.append(client)
        return client

    yield run
    for client in running:
        client.__exit__(None, None, None)


def ask(client: TestClient) -> list[tuple[str, dict]]:
    response = client.post("/api/chat", json={"message": "Co tutaj grać?", "fen": START})
    assert response.status_code == 200
    events = []
    for block in response.text.split("\n\n")[:-1]:
        name, data = block.split("\n")
        events.append(
            (name.removeprefix("event: "), json.loads(data.removeprefix("data: ")))
        )
    return events


def served(options) -> list[str]:
    """The tools that the MCP server of `options` serves, named as Claude names them."""

    async def listed() -> list[str]:
        async with Client(options.mcp_servers["chess"]["instance"]) as server:
            return [tool.name for tool in (await server.list_tools()).tools]

    return [f"mcp__chess__{name}" for name in asyncio.run(listed())]


@pytest.fixture
def stored(config_data) -> None:
    """A Caro-Kann variant to explain and describe, and a collected game to review."""
    data_dir = Path(config_data["data_dir"])
    advance = variant("advance", "d4 d5 e5 Bf5 Nf3 e6", opening=CARO_KANN)
    RepertoireStore(data_dir).save(repertoire(advance, opening=CARO_KANN))
    GameStore(data_dir).add(select_games([archive_game(1)], USERNAME).games)


def options_of_a_question(start):
    claude = ClaudeSubstitute(answer("Tak."))
    ask(start(claude))
    return claude.clients[0].options


def test_only_the_application_s_tools_are_allowed(start):
    options = options_of_a_question(start)

    # No built-in tool exists, and anything that is not on the list is denied.
    assert options.tools == []
    assert options.allowed_tools == ALLOWED_TOOLS
    assert options.permission_mode == "dontAsk"
    assert options.can_use_tool is None
    assert options.add_dirs == []
    assert options.plugins == []
    assert options.agents is None


def test_the_only_mcp_server_serves_exactly_those_tools(start):
    options = options_of_a_question(start)

    assert list(options.mcp_servers) == ["chess"]
    assert served(options) == ALLOWED_TOOLS


@pytest.mark.parametrize("session", SESSIONS)
def test_each_kind_of_session_has_exactly_its_tools(start, stored, session):
    path, body, tools = SESSIONS[session]
    claude = ClaudeSubstitute(answer("Tak."))

    response = start(claude).post(path, json=body)

    assert response.status_code == 200, response.text
    [made] = claude.clients
    assert made.options.tools == []
    assert made.options.allowed_tools == tools
    assert made.options.permission_mode == "dontAsk"
    assert served(made.options) == tools
    # The model requests that one question can take (4.6).
    assert made.options.max_turns == 20
    # The instructions name the search of the games where, and only where, it exists.
    searches = "mcp__chess__find_position_games" in tools
    assert ("find_position_games" in made.options.system_prompt) == searches
    # The instructions say how to get the next page of the games (4.6).
    for name in ("has_next_page", "page"):
        assert (name in made.options.system_prompt) == searches


@pytest.mark.parametrize("session", ["explanation", "description"])
def test_a_session_outside_the_chats_cannot_search_the_games(start, stored, session):
    path, body, _ = SESSIONS[session]
    search = CallTool("find_position_games", {})
    claude = ClaudeSubstitute([init(), search, *answer("Tak.")[1:]])

    start(claude).post(path, json=body)

    [(reply, failed)] = claude.clients[0].tool_results
    assert failed, reply
    assert "opponent-1" not in reply


def test_nothing_of_the_user_s_claude_code_is_loaded(start):
    options = options_of_a_question(start)

    assert options.strict_mcp_config is True
    assert options.setting_sources == []
    assert json.loads(options.settings) == {"crossSessionInbound": "refuse"}
    assert options.skills == []
    assert options.hooks is None
    assert options.extra_args == {"disable-slash-commands": None, "no-chrome": None}
    assert options.env == {
        "ENABLE_TOOL_SEARCH": "false",
        "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
        "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
        "CLAUDE_CODE_DISABLE_ATTACHMENTS": "1",
        "CLAUDE_CODE_DISABLE_TERMINAL_TITLE": "1",
        "CLAUDE_CODE_SKIP_PROMPT_HISTORY": "1",
        "CLAUDE_CODE_MAX_RETRIES": "2",
    }


def test_a_message_is_never_expanded_into_files_or_commands(start):
    options = options_of_a_question(start)

    # Either switch alone stops "@path" from reading a file.
    assert options.verbatim_prompts is True
    assert options.env["CLAUDE_CODE_DISABLE_ATTACHMENTS"] == "1"


def test_claude_works_in_an_empty_directory_of_the_application(start, config_data):
    options = options_of_a_question(start)

    assert options.cwd == str(Path(config_data["data_dir"]) / "assistant")
    assert list(Path(options.cwd).iterdir()) == []


def test_the_model_and_the_instructions_are_the_application_s(start, config_data):
    config_data["assistant"]["model"] = "claude-test-model"

    options = options_of_a_question(start)

    assert options.model == "claude-test-model"
    assert options.include_partial_messages is True
    # A text of its own replaces the Claude Code prompt.
    assert isinstance(options.system_prompt, str)
    assert "po polsku" in options.system_prompt
    assert "wyłącznie z narzędzi" in options.system_prompt


@pytest.mark.parametrize(
    "name",
    [
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "ANTHROPIC_BASE_URL",
        "anthropic_api_key",
        "CLAUDECODE",
        "CLAUDE_CODE_OAUTH_TOKEN",
        "CLAUDE_CODE_USE_BEDROCK",
    ],
)
def test_the_process_has_no_claude_variables_when_claude_starts(start, environment, name):
    environment[name] = "value"
    seen: list[dict] = []

    class Recording(ClaudeSubstitute):
        def __call__(self, options):
            seen.append(dict(os.environ))
            return super().__call__(options)

    ask(start(Recording(answer("Tak."))))

    assert name not in seen[0]


@pytest.mark.parametrize("name", ["CLAUDE_CONFIG_DIR", "LICHESS_TOKEN", "PATH"])
def test_other_variables_stay(start, environment, name):
    environment[name] = "value"

    ask(start(ClaudeSubstitute(answer("Tak."))))

    assert os.environ[name] == "value"


@pytest.mark.parametrize(
    ("account", "kind"),
    [
        ({"tokenSource": "none", "apiProvider": "firstParty"}, "not_logged_in"),
        (SUBSCRIPTION | {"apiKeySource": "ANTHROPIC_API_KEY"}, "not_subscription"),
        (SUBSCRIPTION | {"apiProvider": "bedrock"}, "not_subscription"),
        ({"apiProvider": "firstParty"}, "not_subscription"),
        ({}, "not_subscription"),
        (None, "not_subscription"),
    ],
    ids=["no login", "API key", "other provider", "no subscription", "empty", "absent"],
)
def test_no_question_is_sent_without_a_subscription_login(start, account, kind):
    claude = ClaudeSubstitute(account=account)
    client = start(claude)

    events = ask(client)

    assert [name for name, _ in events] == ["error"]
    assert events[0][1]["kind"] == kind
    assert "/login" in events[0][1]["message"]
    assert claude.prompts == []
    assert claude.clients[0].disconnected


def test_a_login_made_later_is_used_by_the_next_question(start):
    claude = ClaudeSubstitute(answer("Tak."), account={"tokenSource": "none"})
    client = start(claude)
    ask(client)

    claude.account = SUBSCRIPTION

    assert ask(client) == [("text", {"text": "Tak."}), ("done", {})]
    assert len(claude.clients) == 2


@pytest.mark.parametrize(
    "change",
    [
        {"tools": [*ALLOWED_TOOLS, "Bash"]},
        {"tools": ALLOWED_TOOLS[:3]},
        {"tools": None},
        {"mcp_servers": [{"name": "chess"}, {"name": "claude.ai Google Drive"}]},
        {"mcp_servers": []},
        {"apiKeySource": "ANTHROPIC_API_KEY"},
        {"apiKeySource": None},
    ],
    ids=[
        "extra tool",
        "missing tool",
        "no tool list",
        "extra server",
        "no server",
        "API key",
        "no key source",
    ],
)
def test_a_session_with_other_permissions_is_ended(start, change):
    unexpected = [init(**change), text("Nie powinno dojść."), result()]
    claude = ClaudeSubstitute(unexpected, answer("Tak."))
    client = start(claude)

    events = ask(client)

    assert [name for name, _ in events] == ["error"]
    assert events[0][1]["kind"] == "unexpected_permissions"
    assert claude.clients[0].disconnected
    assert ask(client)[-1] == ("done", {})
    assert len(claude.clients) == 2


def test_text_before_the_description_of_the_session_is_not_passed_on(start):
    claude = ClaudeSubstitute([text("Nie powinno dojść."), result()])

    events = ask(start(claude))

    assert [name for name, _ in events] == ["error"]
    assert events[0][1]["kind"] == "unexpected_permissions"
    assert claude.clients[0].disconnected

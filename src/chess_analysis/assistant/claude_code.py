"""How the application runs Claude Code, and what Claude is allowed to do in it.

Claude gets the application's own tools and nothing else: no built-in tools, no
other MCP servers, no settings, memory or files of the user's Claude Code. It
works on the claude.ai login of the installed Claude Code, never on an API key.
Every option below is part of that boundary or of keeping the conversation off
the disk; none of them is enough on its own.
"""

import json
import os
from pathlib import Path

from claude_agent_sdk import ClaudeAgentOptions, SdkMcpTool, create_sdk_mcp_server

from chess_analysis.assistant.failures import (
    AssistantError,
    not_logged_in,
    not_subscription,
    unexpected_permissions,
)

_SERVER = "chess"
# The most model requests that one question can take, tool calls included.
_MAX_TURNS = 20


def remove_claude_environment() -> None:
    """Remove from this process every variable that could change how Claude Code runs.

    Claude Code inherits the environment of this process, and the options can only
    add to it. An API key there would be used, and billed, instead of the login.
    """
    for name in list(os.environ):
        upper = name.upper()
        # The location of the login itself stays.
        if upper.startswith(("ANTHROPIC_", "CLAUDE")) and upper != "CLAUDE_CONFIG_DIR":
            del os.environ[name]


def client_options(
    model: str, system_prompt: str, tools: list[SdkMcpTool], work_dir: Path
) -> ClaudeAgentOptions:
    """The options of a client whose model can use `tools` only.

    `work_dir` is an empty directory of the application's own.
    """
    return ClaudeAgentOptions(
        model=model,
        system_prompt=system_prompt,
        tools=[],
        mcp_servers={_SERVER: create_sdk_mcp_server(name=_SERVER, tools=tools)},
        allowed_tools=_tool_names(tools),
        permission_mode="dontAsk",
        strict_mcp_config=True,
        setting_sources=[],
        settings=json.dumps({"crossSessionInbound": "refuse"}),
        skills=[],
        # Without this, and without the attachment switch below, "@path" in a
        # message reads that file and "/command" runs a command.
        verbatim_prompts=True,
        include_partial_messages=True,
        max_turns=_MAX_TURNS,
        cwd=str(work_dir),
        extra_args={"disable-slash-commands": None, "no-chrome": None},
        env={
            "ENABLE_TOOL_SEARCH": "false",
            "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
            "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
            "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
            "CLAUDE_CODE_DISABLE_ATTACHMENTS": "1",
            # Without it a second model gets the first message, to name the session.
            "CLAUDE_CODE_DISABLE_TERMINAL_TITLE": "1",
            "CLAUDE_CODE_SKIP_PROMPT_HISTORY": "1",
            "CLAUDE_CODE_MAX_RETRIES": "2",
        },
    )


def check_account(server_info: dict | None) -> None:
    """Raise unless the connected Claude Code works on a claude.ai subscription.

    Needs no request to the model. The account holds the user's e-mail address and
    organisation, so nothing of it is logged or repeated.
    """
    account = (server_info or {}).get("account") or {}
    if account.get("tokenSource") == "none":
        raise AssistantError(not_logged_in())
    if (
        account.get("apiKeySource")
        or account.get("apiProvider") != "firstParty"
        or not account.get("subscriptionType")
    ):
        raise AssistantError(not_subscription())


def check_session(init: dict, options: ClaudeAgentOptions) -> None:
    """Raise unless the session that Claude Code reports is the one `options` ask for."""
    tools = init.get("tools")
    servers = [server.get("name") for server in init.get("mcp_servers") or []]
    if (
        init.get("apiKeySource") != "none"
        or tools is None
        or sorted(tools) != sorted(options.allowed_tools)
        or servers != [_SERVER]
    ):
        raise AssistantError(
            unexpected_permissions(),
            f"narzędzia {tools}, serwery MCP {servers}, "
            f"źródło klucza API {init.get('apiKeySource')!r}",
        )


def _tool_names(tools: list[SdkMcpTool]) -> list[str]:
    return [f"mcp__{_SERVER}__{tool.name}" for tool in tools]

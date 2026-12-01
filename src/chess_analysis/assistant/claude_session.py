"""A connected Claude Code process, which keeps its context between messages.

The application starts without this module: it loads the Claude Agent SDK, which
takes about as long as the rest of the start. `conversation` imports it for the
first question.
"""

import asyncio
import dataclasses
import logging
from collections.abc import AsyncIterator, Callable

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    Message,
    RateLimitEvent,
    RateLimitInfo,
    ResultMessage,
    SdkMcpTool,
    StreamEvent,
    SystemMessage,
)

from chess_analysis.assistant.answer import Answer
from chess_analysis.assistant.claude_code import (
    check_account,
    check_session,
    client_options,
    remove_claude_environment,
)
from chess_analysis.assistant.events import AnswerCompleted, AnswerText, ShownLine
from chess_analysis.assistant.failures import (
    NOT_LOGGED_IN,
    AssistantError,
    ended_without_result,
    failed_turn,
    silence,
    unexpected_permissions,
)
from chess_analysis.assistant.prompt import StudyContext, question
from chess_analysis.assistant.tools import (
    chess_tools,
    description_tool,
    position_games_tool,
)
from chess_analysis.catalog.descriptions import RecordedContent
from chess_analysis.config import Config
from chess_analysis.engine import Engine
from chess_analysis.explorer import Explorer
from chess_analysis.position_search import PositionSearch

# Claude Code's working directory, inside the data directory. It stays empty.
_WORK_DIRECTORY = "assistant"
# The longest silence of Claude Code, with no tool running, before an answer is given
# up. Without a network Claude Code can retry for a long time without a result.
_SILENCE_LIMIT_SECONDS = 120
# How long an interrupted turn may take to end before its process is dropped.
_INTERRUPT_LIMIT_SECONDS = 15

_log = logging.getLogger(__name__)


class ClaudeSession:
    """Gives one answer at a time over `engine` and `explorer`, instructed by
    `system_prompt`. With `position_search` Claude can search the user's games for
    the displayed position, and with `offers_game_context` it has the tool that
    tells of a reviewed game.

    `connect` comes first and `close` ends the process, also after a failed connect.
    """

    def __init__(
        self,
        config: Config,
        engine: Engine,
        explorer: Explorer,
        create_client: Callable[[ClaudeAgentOptions], ClaudeSDKClient] | None,
        *,
        system_prompt: str,
        records_descriptions: bool,
        position_search: PositionSearch | None,
        offers_game_context: bool,
    ) -> None:
        remove_claude_environment()
        work_dir = config.data_dir / _WORK_DIRECTORY
        work_dir.mkdir(parents=True, exist_ok=True)
        tools = chess_tools(
            engine,
            explorer,
            config.engine,
            self._show_line,
            lambda: self._context,
            offers_game_context=offers_game_context,
        )
        if position_search is not None:
            tools.append(position_games_tool(position_search, lambda: self._context))
        if records_descriptions:
            tools.append(description_tool(self._description_recorder))
        self._options = client_options(
            config.assistant.model,
            system_prompt,
            [self._counted(chess_tool) for chess_tool in tools],
            work_dir,
        )
        self._client = (create_client or ClaudeSDKClient)(self._options)
        # The answer being given and what the user was looking at when asking for it.
        self._current: Answer | None = None
        self._context: StudyContext | None = None
        # Reported only when it changes, so it outlives a turn.
        self._limit: RateLimitInfo | None = None
        self._running_tools = 0
        self._finished_tools = 0

    async def connect(self) -> None:
        """Start Claude Code. Raises `AssistantError` without a subscription login."""
        await self._client.connect()
        check_account(await self._client.get_server_info())

    async def close(self) -> None:
        try:
            await self._client.disconnect()
        except Exception as error:
            _log.warning("Nie udało się zamknąć Claude Code: %s", type(error).__name__)

    async def exchange(self, message: str, context: StudyContext, answer: Answer) -> None:
        """Send `message` and pass the response on until it ends or is abandoned."""
        self._current, self._context = answer, context
        try:
            await self._client.query(question(message, context))
            await self._read_turn(answer)
        finally:
            self._current = self._context = None

    async def _read_turn(self, answer: Answer) -> None:
        # Set when Claude Code has described the session, which opens the turn.
        begun = asyncio.Event()
        reading = asyncio.create_task(self._relay(answer, begun))
        abandoned = asyncio.create_task(answer.wait_until_abandoned())
        beginning = asyncio.create_task(begun.wait())
        try:
            await asyncio.wait({reading, abandoned}, return_when=asyncio.FIRST_COMPLETED)
            if not reading.done():
                async with asyncio.timeout(_INTERRUPT_LIMIT_SECONDS):
                    # An interrupt that arrives before the turn has begun has no effect.
                    await asyncio.wait(
                        {reading, beginning}, return_when=asyncio.FIRST_COMPLETED
                    )
                    if not reading.done():
                        await self._client.interrupt()
                    # The rest of the turn must be read, or it would open the next answer.
                    await reading
            reading.result()
        finally:
            tasks = (reading, abandoned, beginning)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _relay(self, answer: Answer, begun: asyncio.Event) -> None:
        """Turn Claude's messages into answer events, up to the result that ends the turn."""
        messages = self._client.receive_response()
        error = None
        wrote = False
        new_block = False
        while True:
            message = await self._next_message(messages)
            match message:
                case SystemMessage(subtype="init"):
                    check_session(message.data, self._options)
                    begun.set()
                case StreamEvent(parent_tool_use_id=None):
                    kind = message.event.get("type")
                    delta = message.event.get("delta") or {}
                    if kind == "content_block_start":
                        new_block = True
                    elif kind == "content_block_delta" and delta.get("type") == "text_delta":
                        if not begun.is_set():
                            raise AssistantError(
                                unexpected_permissions(), "odpowiedź przed opisem sesji"
                            )
                        # Text on both sides of a tool call comes in separate blocks.
                        separator = "\n\n" if wrote and new_block else ""
                        answer.emit(AnswerText(separator + delta["text"]))
                        wrote, new_block = True, False
                case AssistantMessage() if message.error is not None:
                    # Its text describes the error and is not a part of the answer.
                    error = message.error
                case RateLimitEvent():
                    self._limit = message.rate_limit_info
                case ResultMessage():
                    if not message.is_error:
                        answer.emit(AnswerCompleted())
                        return
                    failure = failed_turn(message, error, self._limit)
                    # Only a new process is sure to see a new login.
                    if failure.kind == NOT_LOGGED_IN:
                        raise AssistantError(failure)
                    answer.emit(failure)
                    return
                case None:
                    raise AssistantError(ended_without_result())

    async def _next_message(self, messages: AsyncIterator[Message]) -> Message | None:
        waiting = asyncio.ensure_future(anext(messages, None))
        try:
            while True:
                finished_tools = self._finished_tools
                done, _ = await asyncio.wait({waiting}, timeout=_SILENCE_LIMIT_SECONDS)
                if done:
                    return waiting.result()
                # A deep analysis or a paused explorer keeps Claude Code silent.
                if not self._running_tools and finished_tools == self._finished_tools:
                    raise AssistantError(silence())
        finally:
            waiting.cancel()

    def _show_line(self, line: ShownLine) -> None:
        if self._current is not None:
            self._current.emit(line)

    def _description_recorder(self) -> Callable[[RecordedContent], None] | None:
        """What saves the description asked for, while its answer is still wanted."""
        if self._current is None or self._current.finished or self._context is None:
            return None
        return self._context.record_description

    def _counted(self, chess_tool: SdkMcpTool) -> SdkMcpTool:
        async def handle(arguments: dict) -> dict:
            self._running_tools += 1
            try:
                return await chess_tool.handler(arguments)
            finally:
                self._running_tools -= 1
                self._finished_tools += 1

        return dataclasses.replace(chess_tool, handler=handle)

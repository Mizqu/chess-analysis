"""Questions to Claude about the position on the board.

A conversation lives in one Claude Code process, which keeps its context between
messages; an assistant either keeps one or answers every question in a new one.
Each answer runs in a task of its own, so that whoever reads it can stop reading:
the task then interrupts Claude and reads the turn to its end, so that the process
can take a next message.
"""

import asyncio
import dataclasses
import logging
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass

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

from chess_analysis.assistant.claude_code import (
    check_account,
    check_session,
    client_options,
    remove_claude_environment,
)
from chess_analysis.assistant.events import (
    AnswerCompleted,
    AnswerEvent,
    AnswerFailed,
    AnswerText,
    ShownLine,
)
from chess_analysis.assistant.failures import (
    NOT_LOGGED_IN,
    AssistantError,
    broken,
    ended_without_result,
    failed_turn,
    interrupted,
    silence,
    unexpected_permissions,
)
from chess_analysis.assistant.prompt import SYSTEM_PROMPT, StudyContext, question
from chess_analysis.assistant.tools import chess_tools
from chess_analysis.config import Config
from chess_analysis.engine import Engine
from chess_analysis.explorer import Explorer

# Claude Code's working directory, inside the data directory. It stays empty.
_WORK_DIRECTORY = "assistant"
# The longest silence of Claude Code, with no tool running, before an answer is given
# up. Without a network Claude Code can retry for a long time without a result.
_SILENCE_LIMIT_SECONDS = 120
# How long an interrupted turn may take to end before its process is dropped.
_INTERRUPT_LIMIT_SECONDS = 15

_log = logging.getLogger(__name__)

ClientFactory = Callable[[ClaudeAgentOptions], ClaudeSDKClient]


class Answer:
    """The events of one answer, ending with `AnswerCompleted` or `AnswerFailed`."""

    def __init__(self) -> None:
        self._events: asyncio.Queue[AnswerEvent] = asyncio.Queue()
        self._abandoned = asyncio.Event()
        self.finished = False

    async def events(self) -> AsyncIterator[AnswerEvent]:
        while True:
            event = await self._events.get()
            yield event
            if isinstance(event, AnswerCompleted | AnswerFailed):
                return

    def emit(self, event: AnswerEvent) -> None:
        """Add an event; nothing follows the final one."""
        if self.finished:
            return
        self.finished = isinstance(event, AnswerCompleted | AnswerFailed)
        self._events.put_nowait(event)

    def abandon(self) -> None:
        """Stop an unfinished answer; a finished one stays as it is."""
        if self.finished:
            return
        self.emit(interrupted())
        self._abandoned.set()

    async def wait_until_abandoned(self) -> None:
        await self._abandoned.wait()


@dataclass
class _Session:
    """A connected client, which holds the context of the conversation."""

    client: ClaudeSDKClient
    options: ClaudeAgentOptions
    # Reported only when it changes, so it outlives a turn.
    limit: RateLimitInfo | None = None


class Assistant:
    """Answers questions with Claude, one at a time.

    With `keep_conversation` a question continues the conversation of the ones before
    it; without it each question has a conversation of its own, which ends with the
    answer. Belongs to one event loop. `close` ends the Claude Code process.
    """

    def __init__(
        self,
        config: Config,
        engine: Engine,
        explorer: Explorer,
        *,
        create_client: ClientFactory,
        keep_conversation: bool,
    ) -> None:
        self._model = config.assistant.model
        self._work_dir = config.data_dir / _WORK_DIRECTORY
        self._create_client = create_client
        self._keep_conversation = keep_conversation
        self._tools = [
            self._counted(chess_tool)
            for chess_tool in chess_tools(
                engine, explorer, config.engine, self._show_line, lambda: self._context
            )
        ]
        # Held while a question is answered and while the session is ended.
        self._turn = asyncio.Lock()
        self._session: _Session | None = None
        self._closed = False
        # Answers that are waiting for their turn or being given.
        self._open: set[Answer] = set()
        self._current: Answer | None = None
        # What the user was looking at when asking for the current answer.
        self._context: StudyContext | None = None
        self._tasks: set[asyncio.Task] = set()
        self._running_tools = 0
        self._finished_tools = 0

    def ask(self, message: str, context: StudyContext) -> Answer:
        """Start answering `message`, after the answers asked for before it."""
        answer = Answer()
        if self._closed:
            answer.abandon()
            return answer
        self._open.add(answer)
        task = asyncio.create_task(self._answer(message, context, answer))
        # The loop keeps only a weak reference to a task.
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return answer

    async def new_conversation(self) -> None:
        """Stop every unfinished answer and forget the conversation."""
        for answer in list(self._open):
            answer.abandon()
        async with self._turn:
            await self._end_session()

    async def close(self) -> None:
        self._closed = True
        await self.new_conversation()

    async def _answer(self, message: str, context: StudyContext, answer: Answer) -> None:
        try:
            async with self._turn:
                # It may have been abandoned while it waited.
                if answer.finished:
                    return
                self._current, self._context = answer, context
                try:
                    await self._exchange(question(message, context), answer)
                except AssistantError as error:
                    _log.warning("Zakończono sesję Claude Code: %s", error)
                    answer.emit(error.failure)
                    await self._end_session()
                except Exception as error:
                    # Only the type: the text of an SDK error can quote Claude Code's output.
                    _log.error("Błąd rozmowy z Claude Code: %s", type(error).__name__)
                    answer.emit(broken(error))
                    await self._end_session()
                finally:
                    self._current = self._context = None
                    if not self._keep_conversation:
                        await self._end_session()
        finally:
            # A reader never waits for an answer that nothing will finish.
            answer.emit(interrupted())
            self._open.discard(answer)

    async def _exchange(self, prompt: str, answer: Answer) -> None:
        """Send `prompt` and pass the response on until it ends or is abandoned."""
        session = await self._connected()
        if answer.finished:
            return
        await session.client.query(prompt)
        # Set when Claude Code has described the session, which opens the turn.
        begun = asyncio.Event()
        reading = asyncio.create_task(self._relay(session, answer, begun))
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
                        await session.client.interrupt()
                    # The rest of the turn must be read, or it would open the next answer.
                    await reading
            reading.result()
        finally:
            tasks = (reading, abandoned, beginning)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _relay(self, session: _Session, answer: Answer, begun: asyncio.Event) -> None:
        """Turn Claude's messages into answer events, up to the result that ends the turn."""
        messages = session.client.receive_response()
        error = None
        wrote = False
        new_block = False
        while True:
            message = await self._next_message(messages)
            match message:
                case SystemMessage(subtype="init"):
                    check_session(message.data, session.options)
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
                    session.limit = message.rate_limit_info
                case ResultMessage():
                    if not message.is_error:
                        answer.emit(AnswerCompleted())
                        return
                    failure = failed_turn(message, error, session.limit)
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

    async def _connected(self) -> _Session:
        if self._session is None:
            remove_claude_environment()
            self._work_dir.mkdir(parents=True, exist_ok=True)
            options = client_options(self._model, SYSTEM_PROMPT, self._tools, self._work_dir)
            client = self._create_client(options)
            try:
                await client.connect()
                check_account(await client.get_server_info())
            except BaseException:
                await _disconnect(client)
                raise
            self._session = _Session(client, options)
        return self._session

    async def _end_session(self) -> None:
        session, self._session = self._session, None
        if session is not None:
            await _disconnect(session.client)

    def _show_line(self, line: ShownLine) -> None:
        if self._current is not None:
            self._current.emit(line)

    def _counted(self, chess_tool: SdkMcpTool) -> SdkMcpTool:
        async def handle(arguments: dict) -> dict:
            self._running_tools += 1
            try:
                return await chess_tool.handler(arguments)
            finally:
                self._running_tools -= 1
                self._finished_tools += 1

        return dataclasses.replace(chess_tool, handler=handle)


async def _disconnect(client: ClaudeSDKClient) -> None:
    try:
        await client.disconnect()
    except Exception as error:
        _log.warning("Nie udało się zamknąć Claude Code: %s", type(error).__name__)

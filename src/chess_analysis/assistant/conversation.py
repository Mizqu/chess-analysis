"""Questions to Claude about the position on the board.

A conversation lives in one Claude Code process, which keeps its context between
messages; an assistant either keeps one or answers every question in a new one. A
kept conversation is about one subject, a game or no game: a question about another
subject begins a new one, so that what was told about a game stays with that game.
Each answer runs in a task of its own, so that whoever reads it can stop reading:
the task then interrupts Claude and reads the turn to its end, so that the process
can take a next message.
"""

import asyncio
import importlib
import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

from chess_analysis.assistant.answer import Answer
from chess_analysis.assistant.failures import (
    AssistantError,
    broken,
    interrupted,
    unavailable,
)
from chess_analysis.assistant.prompt import StudyContext, instructions
from chess_analysis.config import Config
from chess_analysis.engine import Engine
from chess_analysis.explorer import Explorer
from chess_analysis.position_search import PositionSearch

if TYPE_CHECKING:
    from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient

    from chess_analysis.assistant.claude_session import ClaudeSession

ClientFactory = Callable[["ClaudeAgentOptions"], "ClaudeSDKClient"]

# Loaded with the first question: it loads the Claude Agent SDK.
_SESSION_MODULE = "chess_analysis.assistant.claude_session"

_log = logging.getLogger(__name__)


class Assistant:
    """Answers questions with Claude, one at a time.

    With `keep_conversation` a question continues the conversation of the ones before
    it that are about the same subject (`StudyContext.subject`); without it each question has a conversation of its own, which ends with the
    answer. `create_client` replaces the client that talks to Claude Code. With
    `records_descriptions` Claude also gets the tool that saves a catalog description,
    for the questions whose context takes one. With `position_search` it also gets the
    tool that finds the user's games with the displayed position. Without
    `offers_game_context` it has no tool that tells of a reviewed game. Belongs to one
    event loop. `close` ends the Claude Code process.
    """

    def __init__(
        self,
        config: Config,
        engine: Engine,
        explorer: Explorer,
        *,
        create_client: ClientFactory | None,
        keep_conversation: bool,
        records_descriptions: bool = False,
        position_search: PositionSearch | None = None,
        offers_game_context: bool = True,
    ) -> None:
        self._config = config
        self._engine = engine
        self._explorer = explorer
        self._create_client = create_client
        self._keep_conversation = keep_conversation
        self._records_descriptions = records_descriptions
        self._position_search = position_search
        self._offers_game_context = offers_game_context
        # Held while a question is answered and while the session is ended.
        self._turn = asyncio.Lock()
        self._session: ClaudeSession | None = None
        # What the conversation of the session is about.
        self._subject: str | None = None
        self._closed = False
        # Answers that are waiting for their turn or being given.
        self._open: set[Answer] = set()
        self._tasks: set[asyncio.Task] = set()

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
                try:
                    session = await self._connected(context)
                    # Or while Claude Code was starting.
                    if not answer.finished:
                        await session.exchange(message, context, answer)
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
                    if not self._keep_conversation:
                        await self._end_session()
        finally:
            # A reader never waits for an answer that nothing will finish.
            answer.emit(interrupted())
            self._open.discard(answer)

    async def _connected(self, context: StudyContext) -> "ClaudeSession":
        """The session of the conversation that a question about `context` belongs to."""
        if self._subject != context.subject:
            await self._end_session()
        if self._session is None:
            try:
                # In a thread: loading takes long enough to hold up every other request.
                claude_session = await asyncio.to_thread(
                    importlib.import_module, _SESSION_MODULE
                )
            except Exception as error:
                raise AssistantError(unavailable(error)) from error
            session = claude_session.ClaudeSession(
                self._config,
                self._engine,
                self._explorer,
                self._create_client,
                system_prompt=instructions(
                    context, searches_games=self._position_search is not None
                ),
                records_descriptions=self._records_descriptions,
                position_search=self._position_search,
                offers_game_context=self._offers_game_context,
            )
            try:
                await session.connect()
            except BaseException:
                await session.close()
                raise
            self._session, self._subject = session, context.subject
        return self._session

    async def _end_session(self) -> None:
        session, self._session = self._session, None
        if session is not None:
            await session.close()

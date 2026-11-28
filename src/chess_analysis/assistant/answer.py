"""One answer: the events that arrive while it is given, and giving it up."""

import asyncio
from collections.abc import AsyncIterator

from chess_analysis.assistant.events import AnswerCompleted, AnswerEvent, AnswerFailed
from chess_analysis.assistant.failures import interrupted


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

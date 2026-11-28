"""Claude's answers as server-sent events: `text` and `board`, then `error` or `done`."""

import dataclasses
from collections.abc import AsyncIterator

from chess_analysis.assistant import (
    Answer,
    AnswerCompleted,
    AnswerEvent,
    AnswerFailed,
    AnswerText,
    ShownLine,
)

_EVENT_NAMES: dict[type[AnswerEvent], str] = {
    AnswerText: "text",
    ShownLine: "board",
    AnswerFailed: "error",
    AnswerCompleted: "done",
}


def named_event(event: AnswerEvent) -> tuple[str, dict]:
    """The name and the data of the event that tells the browser about `event`."""
    return _EVENT_NAMES[type(event)], dataclasses.asdict(event)


async def named_events(answer: Answer) -> AsyncIterator[tuple[str, dict]]:
    async for event in answer.events():
        yield named_event(event)

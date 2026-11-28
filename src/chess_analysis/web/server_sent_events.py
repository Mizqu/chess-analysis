"""Stream named events to the browser as server-sent events."""

import json
from collections.abc import AsyncIterator, Callable

from starlette.responses import StreamingResponse
from starlette.types import Receive, Scope, Send


class EventStream(StreamingResponse):
    """Sends `events`, pairs of an event name and its JSON data, as they come.

    `on_close`, when given, is called when the response is over, also when the
    reader left before the last event. A generator's own cleanup cannot tell: one
    that waits to be asked for its next event is not closed when the reader leaves.
    """

    def __init__(
        self,
        events: AsyncIterator[tuple[str, dict]],
        *,
        on_close: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(
            _encode(events),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store"},
        )
        self._on_close = on_close

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            if self._on_close is not None:
                self._on_close()


async def _encode(events: AsyncIterator[tuple[str, dict]]) -> AsyncIterator[str]:
    async for name, data in events:
        # JSON escapes line breaks, so the data is always one line.
        yield f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

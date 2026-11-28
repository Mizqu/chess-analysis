"""A substitute for the Claude Agent SDK client that plays turns written in a test.

A turn is a list of steps, taken one by one while the response is read: SDK
messages to deliver, tool calls made through the MCP server that the application
configured, pauses and failures. As in the SDK, all turns of a client share one
stream, so whatever is left unread of a turn opens the next response. As in Claude
Code, an interrupt that arrives before the turn has described its session is
answered and has no effect.
"""

import asyncio
import threading
from dataclasses import dataclass

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    RateLimitEvent,
    RateLimitInfo,
    ResultMessage,
    StreamEvent,
    SystemMessage,
    TextBlock,
)
from mcp.client import Client

SUBSCRIPTION = {"apiProvider": "firstParty", "subscriptionType": "Claude Max"}


@dataclass(frozen=True)
class Init:
    """The description of the session, as the options ask for it unless changed."""

    change: dict


@dataclass(frozen=True)
class CallTool:
    name: str
    arguments: dict


@dataclass(frozen=True)
class Pause:
    """Deliver nothing until the turn is interrupted, or for `seconds`."""

    seconds: float | None = None


class StreamEnd:
    """The stream closes without a result."""


def init(**change) -> Init:
    return Init(change)


def block_start() -> StreamEvent:
    return StreamEvent(uuid="u", session_id="s", event={"type": "content_block_start"})


def text(piece: str) -> StreamEvent:
    delta = {"type": "text_delta", "text": piece}
    return StreamEvent(
        uuid="u", session_id="s", event={"type": "content_block_delta", "delta": delta}
    )


def error_message(error: str) -> AssistantMessage:
    return AssistantMessage(
        content=[TextBlock("text of the error")], model="<synthetic>", error=error
    )


def limit_event(**info) -> RateLimitEvent:
    return RateLimitEvent(rate_limit_info=RateLimitInfo(**info), uuid="u", session_id="s")


def result(**change) -> ResultMessage:
    fields = {
        "subtype": "success",
        "duration_ms": 1,
        "duration_api_ms": 1,
        "is_error": False,
        "num_turns": 1,
        "session_id": "s",
    }
    return ResultMessage(**(fields | change))


def answer(*pieces: str) -> list:
    """A turn that says `pieces` and succeeds."""
    return [init(), block_start(), *(text(piece) for piece in pieces), result()]


class ClaudeSubstitute:
    """Creates the clients; every question takes the next turn, whichever client asks."""

    def __init__(self, *turns: list, account: dict | None = SUBSCRIPTION) -> None:
        self.turns = list(turns)
        self.account = account
        # Raised by the next connections, one each.
        self.connect_errors: list[Exception] = []
        self.interrupt_hangs = False
        self.clients: list[SubstituteClient] = []
        # Set when any client is interrupted; tests wait for it from their own thread.
        self.interrupted = threading.Event()

    def __call__(self, options: ClaudeAgentOptions) -> "SubstituteClient":
        client = SubstituteClient(self, options)
        self.clients.append(client)
        return client

    @property
    def prompts(self) -> list[str]:
        return [prompt for client in self.clients for prompt in client.prompts]


class SubstituteClient:
    def __init__(self, claude: ClaudeSubstitute, options: ClaudeAgentOptions) -> None:
        self.options = options
        self.prompts: list[str] = []
        self.tool_results: list[tuple[str, bool]] = []
        self.interrupts = 0
        self.connected = False
        self.disconnected = False
        self._claude = claude
        self._steps: asyncio.Queue = asyncio.Queue()
        self._begun = False
        self._interrupt = asyncio.Event()

    async def connect(self) -> None:
        if self._claude.connect_errors:
            raise self._claude.connect_errors.pop(0)
        self.connected = True

    async def disconnect(self) -> None:
        self.disconnected = True

    async def get_server_info(self) -> dict:
        return {"account": self._claude.account}

    async def query(self, prompt: str) -> None:
        assert self.connected and not self.disconnected
        self.prompts.append(prompt)
        self._begun = False
        self._interrupt.clear()
        for step in self._claude.turns.pop(0):
            self._steps.put_nowait(step)

    async def interrupt(self) -> None:
        self.interrupts += 1
        if self._claude.interrupt_hangs:
            await asyncio.Event().wait()
        if not self._begun:
            return
        self._interrupt.set()
        self._claude.interrupted.set()

    async def receive_response(self):
        while True:
            step = await self._steps.get()
            match step:
                case Init(change=change):
                    self._begun = True
                    yield SystemMessage(subtype="init", data=self._session() | change)
                case CallTool(name=name, arguments=arguments):
                    await self._call(name, arguments)
                case Pause(seconds=None):
                    await self._interrupt.wait()
                case Pause(seconds=seconds):
                    await asyncio.sleep(seconds)
                case StreamEnd():
                    return
                case Exception():
                    raise step
                case _:
                    yield step
                    if isinstance(step, ResultMessage):
                        return

    def _session(self) -> dict:
        return {
            "apiKeySource": "none",
            "tools": list(self.options.allowed_tools),
            "mcp_servers": [{"name": "chess", "status": "connected"}],
        }

    async def _call(self, name: str, arguments: dict) -> None:
        async with Client(self.options.mcp_servers["chess"]["instance"]) as tools:
            reply = await tools.call_tool(name, arguments)
        self.tool_results.append((reply.content[0].text, bool(reply.is_error)))

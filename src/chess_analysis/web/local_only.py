"""Reject requests that do not come from the application's own local address.

Listening on the loopback address keeps other computers out. The `Host` check
stops DNS rebinding and the `Origin` check stops other web pages open in the
user's browser from calling the application.
"""

from starlette.datastructures import Headers
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send
from starlette.websockets import WebSocketClose

LOOPBACK_HOST = "127.0.0.1"
_LOCAL_NAMES = (LOOPBACK_HOST, "localhost")
_HTTP_PORT = 80
_POLICY_VIOLATION = 1008


class LocalOnlyMiddleware:
    def __init__(self, app: ASGIApp, port: int) -> None:
        self._app = app
        authorities = {f"{name}:{port}" for name in _LOCAL_NAMES}
        if port == _HTTP_PORT:
            # Browsers leave the scheme's own port out of both headers.
            authorities.update(_LOCAL_NAMES)
        self._hosts = frozenset(authorities)
        self._origins = frozenset(f"http://{authority}" for authority in authorities)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan" or self._is_local(Headers(scope=scope)):
            await self._app(scope, receive, send)
        elif scope["type"] == "websocket":
            await WebSocketClose(code=_POLICY_VIOLATION)(scope, receive, send)
        else:
            rejection = PlainTextResponse(
                "Odrzucono żądanie: obcy nagłówek Host lub Origin.", status_code=403
            )
            await rejection(scope, receive, send)

    def _is_local(self, headers: Headers) -> bool:
        hosts = headers.getlist("host")
        # A request without `Origin` is a navigation or comes from outside a browser.
        return (
            len(hosts) == 1
            and hosts[0].lower() in self._hosts
            and all(origin in self._origins for origin in headers.getlist("origin"))
        )

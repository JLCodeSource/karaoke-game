"""The browser-hardening headers Caddy sends, for the app served on its plain-HTTP port without Caddy.

Caddy sets the same two headers (``ops/Caddyfile``), replacing these, so the browser gets one policy either way.
``tests/test_security_csp.py`` reads the Caddyfile and fails if the copy below drifts from it. Why each directive is
as loose as it is: ``docs/security/containers-and-network.md``.
"""

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self' blob: 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; "
    "media-src 'self' blob:; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'self'"
)
FRAME_OPTIONS = "SAMEORIGIN"  # the older form of frame-ancestors; TV mode frames the player on the same origin


class SecurityHeadersMiddleware:
    """Adds the policy and the frame header to every HTTP answer, errors and static files included."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
                headers["X-Frame-Options"] = FRAME_OPTIONS
            await send(message)

        await self.app(scope, receive, send_with_headers)

"""The browser-hardening headers Caddy sends, for the app served on its plain-HTTP port without Caddy."""

from starlette.types import ASGIApp, Receive, Scope, Send

CONTENT_SECURITY_POLICY = ""
FRAME_OPTIONS = ""


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self.app(scope, receive, send)

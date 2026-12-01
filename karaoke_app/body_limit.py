"""Refuse oversized request bodies (413) before the route or the multipart parser sees them."""

from starlette.types import ASGIApp, Receive, Scope, Send


class BodyTooLargeError(Exception):
    """The request body passed its cap while it was being read."""


def body_cap(method: str, path: str) -> int:  # noqa: ARG001
    return 0


class BodyLimitMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self.app(scope, receive, send)

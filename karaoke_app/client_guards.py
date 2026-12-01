"""What a request says about its caller, for the routes that guard on it: the caller's address and the site it came from."""

from typing import NoReturn
from urllib.parse import urlsplit

from fastapi import HTTPException, Request, status


def address_key(request: Request) -> str:
    """The limiter key for the caller's address: the real client's, as uvicorn resolved it from the trusted proxy."""
    return f"addr:{request.client.host if request.client else '?'}"


def same_origin(request: Request) -> None:
    """Refuse a state-changing request sent from another site's page (cross-site request forgery).

    A browser says where a request came from: ``Origin`` (``null`` for a sandboxed or redirected page) and
    ``Sec-Fetch-Site``. A request with neither (curl, scripts, the batch runner) is not from a page, so it passes.
    """
    origin = request.headers.get("origin")
    cross_origin = origin is not None and (origin == "null" or urlsplit(origin).netloc != request.headers.get("host"))
    if cross_origin or request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Requests from other sites are not accepted")


def refuse_too_many_requests(message: str, wait: int) -> NoReturn:
    """Answer 429 as every limiter does: ``wait`` is the whole seconds until the caller may try again."""
    raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, message, headers={"Retry-After": str(wait)})

"""What a request says about its caller, for the routes that guard on it: the caller's address and the site it came from."""

from collections.abc import Mapping
from typing import NoReturn
from urllib.parse import urlsplit

from fastapi import HTTPException, Request, status
from starlette.requests import HTTPConnection


def over_https(request: Request) -> bool:
    """The browser reached us over HTTPS (directly, or through the proxy that says so): cookies get Secure."""
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"


def address_key(request: HTTPConnection) -> str:
    """The limiter key for the caller's address: the real client's, as uvicorn resolved it from the trusted proxy."""
    return f"addr:{request.client.host if request.client else '?'}"


def is_cross_origin(headers: Mapping[str, str]) -> bool:
    """True when the headers say a page on another site sent this (an ``Origin`` that is not the ``Host``, or ``null``)."""
    origin = headers.get("origin")
    return origin is not None and (origin == "null" or urlsplit(origin).netloc != headers.get("host"))


def same_origin(request: Request) -> None:
    """Refuse a state-changing request sent from another site's page (cross-site request forgery).

    A browser says where a request came from: ``Origin`` (``null`` for a sandboxed or redirected page) and
    ``Sec-Fetch-Site``. A request with neither (curl, scripts, the batch runner) is not from a page, so it passes.
    """
    if is_cross_origin(request.headers) or request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Requests from other sites are not accepted")


def refuse_too_many_requests(message: str, wait: int) -> NoReturn:
    """Answer 429 as every limiter does: ``wait`` is the whole seconds until the caller may try again."""
    raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, message, headers={"Retry-After": str(wait)})

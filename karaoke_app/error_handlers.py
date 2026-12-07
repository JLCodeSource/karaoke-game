"""What a failed request tells the caller: enough to fix their request, never how the server is built.

* An unhandled error is a generic JSON 500 with an ``error_id``. The id is logged beside the traceback, so an operator
  finds the cause from the response and the caller never sees it.
* A 5xx ``HTTPException`` raised ``from`` a caught error loses its detail (routes put broker and storage errors in
  it, which name internal hosts and paths). A 4xx one, or a 5xx with no cause (``KARAOKE_API_KEY`` is not set), keeps
  its message, which was written for the caller.
* A validation error (422) says which field is wrong and why, not the value that was sent (passwords included).
"""

import secrets
from http import HTTPStatus
from typing import cast

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from shared.utils.logger import logger


async def unhandled_error(request: Request, exc: Exception) -> JSONResponse:
    error_id = secrets.token_hex(6)
    logger.error("unhandled error %s on %s %s", error_id, request.method, request.url.path, exc_info=exc)
    return JSONResponse({"detail": "Internal server error", "error_id": error_id}, status_code=500)


def refusal(status_code: int, detail: str, err: Exception, what: str) -> HTTPException:
    """An HTTP error that says ``detail`` (written for the caller) and logs ``err``, which may hold paths or input.

    ``what`` names the request or job, with its id, so the log line is found from the song or job in hand.
    """
    logger.warning("%s refused: %s", what, detail, exc_info=err)
    return HTTPException(status_code, detail)


async def http_error(request: Request, error: Exception) -> Response:
    exc = cast("StarletteHTTPException", error)  # registered for this type only; starlette types every handler as Exception
    if exc.status_code < 500 or exc.__cause__ is None:  # no cause: the route wrote the message for the caller
        return await http_exception_handler(request, exc)
    detail = HTTPStatus(exc.status_code).phrase.capitalize()
    return JSONResponse({"detail": detail}, status_code=exc.status_code, headers=exc.headers)


async def invalid_request(_request: Request, error: Exception) -> JSONResponse:
    exc = cast("RequestValidationError", error)  # registered for this type only
    detail = [{"type": error["type"], "loc": error["loc"], "msg": error["msg"]} for error in exc.errors()]
    return JSONResponse({"detail": jsonable_encoder(detail)}, status_code=422)


def register(app: FastAPI) -> None:
    app.add_exception_handler(Exception, unhandled_error)
    app.add_exception_handler(StarletteHTTPException, http_error)
    app.add_exception_handler(RequestValidationError, invalid_request)

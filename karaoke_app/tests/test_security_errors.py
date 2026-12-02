"""Error responses are generic: no traceback, path, internal host or echoed input (karaoke-security-logging-and-pii)."""

import logging
from collections.abc import Iterator

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel
from starlette.routing import Mount

import main
from shared.utils.logger import RedactingFilter

INTERNAL = "connect to redpanda:9092 failed in /app/karaoke_app/publisher.py line 88"


class Form(BaseModel):
    name: str
    password: str


def _broker_down() -> None:
    raise ConnectionError(INTERNAL)


def _app() -> FastAPI:
    """A fresh app with the real handlers and a few routes that fail in the ways real ones can."""
    app = main.make_app(api_docs=False)

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError(INTERNAL)

    @app.get("/unavailable")
    async def unavailable() -> None:
        try:
            _broker_down()
        except ConnectionError as err:
            raise HTTPException(503, f"Could not queue processing: {err}") from err

    @app.get("/not-configured")
    async def not_configured() -> None:
        raise HTTPException(503, "KARAOKE_API_KEY is not set: the endpoint is disabled")

    @app.get("/missing")
    async def missing() -> None:
        raise HTTPException(404, "Song not found")

    @app.post("/form")
    async def form(body: Form) -> None:
        raise AssertionError(body)

    app.router.routes.sort(key=lambda route: isinstance(route, Mount))  # the static site's catch-all mount goes last
    return app


@pytest.fixture
def client() -> TestClient:
    return TestClient(_app(), raise_server_exceptions=False)


def test_an_unhandled_error_is_a_generic_json_500(client: TestClient) -> None:
    response = client.get("/boom")
    assert response.status_code == 500
    assert response.headers["content-type"] == "application/json"
    body = response.json()
    assert body["detail"] == "Internal server error"
    for leak in ("Traceback", "redpanda", "/app/", ".py", "RuntimeError", "9092"):
        assert leak not in response.text
    assert isinstance(body["error_id"], str)
    assert len(body["error_id"]) >= 8


@pytest.fixture
def logged() -> Iterator[list[logging.LogRecord]]:
    """The records the shared logger gets while a test runs."""
    records: list[logging.LogRecord] = []

    class Collect(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    logger = logging.getLogger("karaoke")
    handler = Collect()
    logger.addHandler(handler)
    yield records
    logger.removeHandler(handler)


def test_the_error_id_ties_the_response_to_the_logged_traceback(client: TestClient, logged: list[logging.LogRecord]) -> None:
    error_id = client.get("/boom").json()["error_id"]
    matching = [record for record in logged if error_id in record.getMessage()]
    assert matching, "the error is logged with its id, so it can be found from the response"
    assert matching[0].exc_info is not None


def test_a_server_error_built_from_a_caught_one_does_not_pass_its_text_on(client: TestClient) -> None:
    response = client.get("/unavailable")
    assert response.status_code == 503
    assert "redpanda" not in response.text
    assert "/app/" not in response.text
    assert response.json()["detail"] == "Service unavailable"


def test_a_deliberate_server_side_message_is_kept(client: TestClient) -> None:
    response = client.get("/not-configured")
    assert (response.status_code, response.json()) == (503, {"detail": "KARAOKE_API_KEY is not set: the endpoint is disabled"})


def test_a_client_side_http_error_keeps_its_message(client: TestClient) -> None:
    response = client.get("/missing")
    assert (response.status_code, response.json()) == (404, {"detail": "Song not found"})


def test_a_validation_error_does_not_echo_what_was_sent(client: TestClient) -> None:
    response = client.post("/form", json={"name": 5, "password": "hunter2-not-a-secret"})
    assert response.status_code == 422
    assert "hunter2" not in response.text
    detail = response.json()["detail"]
    assert detail[0]["loc"] == ["body", "name"], "which field is wrong is still said"
    assert "input" not in detail[0]


@pytest.mark.parametrize("name", ["uvicorn.access", "uvicorn.error"])
def test_making_the_app_redacts_uvicorns_own_logs(name: str) -> None:
    """uvicorn writes every request URL, and the phone WebSocket's carries its token in the query."""
    uvicorn_logger = logging.getLogger(name)
    for existing in [f for f in uvicorn_logger.filters if isinstance(f, RedactingFilter)]:
        uvicorn_logger.removeFilter(existing)
    main.make_app(api_docs=False)
    assert any(isinstance(f, RedactingFilter) for f in uvicorn_logger.filters)

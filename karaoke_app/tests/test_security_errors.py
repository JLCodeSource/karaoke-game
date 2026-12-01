"""Error responses are generic: no traceback, path, internal host or echoed input (karaoke-security-logging-and-pii)."""

import logging

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel
from starlette.routing import Mount

import main

INTERNAL = "connect to redpanda:9092 failed in /app/karaoke_app/publisher.py line 88"


class Form(BaseModel):
    name: str
    password: str


def _app() -> FastAPI:
    """A fresh app with the real handlers and a few routes that fail in the ways real ones can."""
    app = main.make_app(api_docs=False)

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError(INTERNAL)

    @app.get("/unavailable")
    async def unavailable() -> None:
        raise HTTPException(503, f"Could not queue processing: {INTERNAL}")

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


def test_the_error_id_ties_the_response_to_the_logged_traceback(client: TestClient) -> None:
    records: list[logging.LogRecord] = []

    class Collect(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    logger = logging.getLogger("karaoke")
    handler = Collect()
    logger.addHandler(handler)
    try:
        error_id = client.get("/boom").json()["error_id"]
    finally:
        logger.removeHandler(handler)
    logged = [record for record in records if error_id in record.getMessage()]
    assert logged, "the error is logged with its id, so it can be found from the response"
    assert logged[0].exc_info is not None


def test_a_server_side_http_error_does_not_pass_its_detail_on(client: TestClient) -> None:
    response = client.get("/unavailable")
    assert response.status_code == 503
    assert "redpanda" not in response.text
    assert "/app/" not in response.text
    assert response.json()["detail"] == "Service unavailable"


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

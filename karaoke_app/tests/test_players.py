"""Player accounts against a real Postgres (skipped without TEST_DATABASE_URL), and the sign-in rate limiter."""

import asyncio
import importlib
import secrets
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from db import make_engine
from players_routes import COOKIE, LoginLimiter

PASSWORD = secrets.token_urlsafe(16)  # a fresh one each run: nothing secret in the source


@pytest.fixture
def api(database_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    async def wipe() -> None:
        engine = make_engine(database_url)
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE players CASCADE"))
        await engine.dispose()

    asyncio.run(wipe())
    monkeypatch.setenv("DATABASE_URL", database_url)
    routes = importlib.import_module("players_routes")
    monkeypatch.setattr(routes, "limiter", LoginLimiter(limit=3))
    with TestClient(importlib.import_module("main").app, base_url="http://game.test") as client:
        yield client


def test_create_an_account_and_stay_signed_in(api: TestClient) -> None:
    created = api.post("/api/v1/players", json={"name": "  Ann   Lee ", "password": PASSWORD})
    assert created.status_code == 201
    assert created.json()["name"] == "Ann Lee"
    cookie = created.headers["set-cookie"]
    assert f"{COOKIE}=" in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie
    assert "Secure" not in cookie, "plain HTTP: a Secure cookie would never come back"
    assert api.get("/api/v1/me").json()["name"] == "Ann Lee"


def test_names_are_unique_ignoring_case_and_passwords_have_a_minimum(api: TestClient) -> None:
    api.post("/api/v1/players", json={"name": "Ann", "password": PASSWORD})
    assert api.post("/api/v1/players", json={"name": "ANN", "password": PASSWORD}).status_code == 409
    assert api.post("/api/v1/players", json={"name": "Bob", "password": "short"}).status_code == 422
    assert api.post("/api/v1/players", json={"name": "   ", "password": PASSWORD}).status_code == 422


def test_sign_out_and_back_in(api: TestClient) -> None:
    api.post("/api/v1/players", json={"name": "Ann", "password": PASSWORD})
    assert api.delete("/api/v1/sessions").status_code == 204
    assert api.get("/api/v1/me").status_code == 401
    signed_in = api.post("/api/v1/sessions", json={"name": "ann", "password": PASSWORD})
    assert (signed_in.status_code, signed_in.json()["name"]) == (200, "Ann")
    assert api.get("/api/v1/me").status_code == 200


def test_wrong_password_and_unknown_name_look_the_same(api: TestClient) -> None:
    api.post("/api/v1/players", json={"name": "Ann", "password": PASSWORD})
    api.cookies.clear()
    wrong = api.post("/api/v1/sessions", json={"name": "Ann", "password": "not it at all"})
    unknown = api.post("/api/v1/sessions", json={"name": "Nobody", "password": PASSWORD})
    assert (
        (wrong.status_code, wrong.json())
        == (unknown.status_code, unknown.json())
        == (401, {"detail": "Wrong name or password"})
    )


def test_too_many_failures_are_slowed_down(api: TestClient) -> None:
    api.post("/api/v1/players", json={"name": "Ann", "password": PASSWORD})
    for _ in range(3):
        api.post("/api/v1/sessions", json={"name": "Ann", "password": "guess guess guess"})
    blocked = api.post("/api/v1/sessions", json={"name": "Ann", "password": PASSWORD})
    assert blocked.status_code == 429, "even the right password waits"
    assert int(blocked.headers["retry-after"]) > 0


def test_requests_from_other_sites_are_refused(api: TestClient) -> None:
    evil = {"Origin": "https://evil.example"}
    assert api.post("/api/v1/players", json={"name": "Ann", "password": PASSWORD}, headers=evil).status_code == 403
    ok = api.post("/api/v1/players", json={"name": "Ann", "password": PASSWORD}, headers={"Origin": "http://game.test"})
    assert ok.status_code == 201
    assert api.delete("/api/v1/sessions", headers=evil).status_code == 403


def test_https_cookies_are_secure(api: TestClient) -> None:
    created = api.post("/api/v1/players", json={"name": "Ann", "password": PASSWORD}, headers={"X-Forwarded-Proto": "https"})
    assert "Secure" in created.headers["set-cookie"]


def test_a_made_up_session_is_nobody(api: TestClient) -> None:
    api.cookies.set(COOKIE, "made-up-token")
    assert api.get("/api/v1/me").status_code == 401


def test_without_the_database_accounts_are_unavailable(client: TestClient) -> None:
    assert client.get("/api/v1/me").status_code == 503


def test_the_limiter_forgets_old_failures_and_success_clears_a_name() -> None:
    now = [0.0]
    limiter = LoginLimiter(limit=2, window=60, clock=lambda: now[0])
    limiter.failed("name:ann", "addr:1")
    limiter.failed("name:ann", "addr:1")
    assert limiter.retry_after("name:ann") == 61
    now[0] = 61
    assert limiter.retry_after("name:ann") is None
    limiter.failed("name:bob")
    limiter.succeeded("name:bob")
    limiter.failed("name:bob")
    assert limiter.retry_after("name:bob") is None

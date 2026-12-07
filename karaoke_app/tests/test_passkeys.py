"""Passkeys: add one while signed in, then sign in with it alone (real Postgres; skipped without TEST_DATABASE_URL)."""

import asyncio
import importlib
import secrets
from collections.abc import Iterator

import httpx2
import pytest
from fastapi.testclient import TestClient
from soft_authenticator import SoftAuthenticator
from sqlalchemy import text

from db import make_engine
from players_routes import COOKIE, LoginLimiter

PASSWORD = secrets.token_urlsafe(16)  # a fresh one each run: nothing secret in the source
ORIGIN = "http://localhost"


@pytest.fixture
def api(database_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    async def wipe() -> None:
        engine = make_engine(database_url)
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE players CASCADE"))
        await engine.dispose()

    asyncio.run(wipe())
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setattr(importlib.import_module("players_routes"), "limiter", LoginLimiter(limit=5))
    with TestClient(importlib.import_module("main").app, base_url=ORIGIN) as client:
        client.post("/api/v1/players", json={"name": "Ann", "password": PASSWORD})
        yield client


def add_passkey(api: TestClient) -> SoftAuthenticator:
    device = SoftAuthenticator(ORIGIN, "localhost")
    options = api.post("/api/v1/me/passkeys/options").json()
    assert options["rp"]["id"] == "localhost"
    assert options["authenticatorSelection"]["residentKey"] == "required", "a passkey, so signing in needs no name"
    added = api.post("/api/v1/me/passkeys", json={"credential": device.register(options)})
    assert added.status_code == 200, added.text
    return device


def sign_in_with(api: TestClient, device: SoftAuthenticator, **kw: str) -> httpx2.Response:
    options = api.post("/api/v1/passkeys/options").json()
    return api.post("/api/v1/passkeys/sign-in", json={"credential": device.sign_in(options, **kw)})


def test_add_a_passkey_and_sign_in_with_it_alone(api: TestClient) -> None:
    device = add_passkey(api)
    listed = api.get("/api/v1/me/passkeys").json()
    assert len(listed["passkeys"]) == 1
    api.delete("/api/v1/sessions")
    api.cookies.clear()
    signed_in = sign_in_with(api, device)
    assert (signed_in.status_code, signed_in.json()["name"]) == (200, "Ann")
    assert COOKIE in signed_in.headers["set-cookie"]
    assert api.get("/api/v1/me").json()["name"] == "Ann"


def test_a_passkey_skips_the_app_code(api: TestClient) -> None:
    import pyotp

    setup = api.post("/api/v1/me/totp").json()
    api.post("/api/v1/me/totp/confirm", json={"code": pyotp.TOTP(setup["secret"]).now()})
    device = add_passkey(api)
    api.delete("/api/v1/sessions")
    assert sign_in_with(api, device).status_code == 200, "the device already checked who you are"


def test_a_challenge_works_once(api: TestClient) -> None:
    device = add_passkey(api)
    api.delete("/api/v1/sessions")
    options = api.post("/api/v1/passkeys/options").json()
    answer = device.sign_in(options)
    assert api.post("/api/v1/passkeys/sign-in", json={"credential": answer}).status_code == 200
    replay = api.post("/api/v1/passkeys/sign-in", json={"credential": answer})
    assert replay.status_code == 401


def test_another_sites_answer_is_refused(api: TestClient) -> None:
    device = add_passkey(api)
    api.delete("/api/v1/sessions")
    assert sign_in_with(api, device, origin="https://evil.example").status_code == 401


def test_an_unknown_passkey_is_refused(api: TestClient) -> None:
    stranger = SoftAuthenticator(ORIGIN, "localhost")
    stranger.user_handle = b"x" * 16
    assert sign_in_with(api, stranger).status_code == 401


def test_removing_a_passkey(api: TestClient) -> None:
    device = add_passkey(api)
    [passkey] = api.get("/api/v1/me/passkeys").json()["passkeys"]
    assert api.post(f"/api/v1/me/passkeys/{passkey['id']}/remove").status_code == 200
    assert api.get("/api/v1/me/passkeys").json() == {"passkeys": []}
    api.delete("/api/v1/sessions")
    assert sign_in_with(api, device).status_code == 401


def test_adding_needs_a_signed_in_player_and_a_fresh_challenge(api: TestClient) -> None:
    device = SoftAuthenticator(ORIGIN, "localhost")
    options = api.post("/api/v1/me/passkeys/options").json()
    answer = device.register(options)
    assert api.post("/api/v1/me/passkeys", json={"credential": answer}).status_code == 200
    assert api.post("/api/v1/me/passkeys", json={"credential": answer}).status_code == 400, "the challenge is used up"
    api.delete("/api/v1/sessions")
    assert api.post("/api/v1/me/passkeys/options").status_code == 401


def test_removing_unknown_passkeys_is_slowed_down_and_the_real_one_then_waits(api: TestClient) -> None:
    add_passkey(api)
    [passkey] = api.get("/api/v1/me/passkeys").json()["passkeys"]
    unknown = "00000000-0000-4000-8000-000000000000"
    assert [api.post(f"/api/v1/me/passkeys/{unknown}/remove").status_code for _ in range(5)] == [404] * 5

    over = api.post(f"/api/v1/me/passkeys/{passkey['id']}/remove")
    assert over.status_code == 429, "even the right id waits"
    assert int(over.headers["Retry-After"]) >= 1
    assert len(api.get("/api/v1/me/passkeys").json()["passkeys"]) == 1

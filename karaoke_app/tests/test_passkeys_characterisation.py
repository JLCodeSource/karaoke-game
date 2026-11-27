"""Characterisation: the passkey routes' refusals, with the soft authenticator on a real Postgres."""

import asyncio
import importlib
import secrets
import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from soft_authenticator import CreationOptions, SoftAuthenticator
from sqlalchemy import text

from db import make_engine
from players_routes import LoginLimiter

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
    for module in ("players_routes", "passkeys_routes"):  # passkeys_routes imported the limiter by name: patch both
        monkeypatch.setattr(importlib.import_module(module), "limiter", LoginLimiter(limit=3))
    with TestClient(importlib.import_module("main").app, base_url=ORIGIN) as client:
        client.post("/api/v1/players", json={"name": "Ann", "password": PASSWORD})
        yield client


def test_an_answer_that_is_not_a_passkey_answer_is_a_bad_request(api: TestClient) -> None:
    for credential in ({}, {"response": {"clientDataJSON": "!!not base64 json"}}, {"response": "text"}):
        refused = api.post("/api/v1/me/passkeys", json={"credential": credential})
        assert (refused.status_code, refused.json()["detail"]) == (400, "Not a passkey answer")


def test_a_registration_from_another_site_cannot_be_checked(api: TestClient) -> None:
    device = SoftAuthenticator(ORIGIN, "localhost")
    options = api.post("/api/v1/me/passkeys/options").json()
    refused = api.post("/api/v1/me/passkeys", json={"credential": device.register(options, origin="https://evil.example")})
    assert (refused.status_code, refused.json()["detail"]) == (400, "The passkey could not be checked")
    assert api.get("/api/v1/me/passkeys").json() == {"passkeys": []}


def test_a_challenge_issued_for_signing_in_cannot_add_a_passkey(api: TestClient) -> None:
    device = SoftAuthenticator(ORIGIN, "localhost")
    sign_in_options = api.post("/api/v1/passkeys/options").json()
    creation: CreationOptions = {"challenge": sign_in_options["challenge"], "user": {"id": "AAAA"}}
    refused = api.post("/api/v1/me/passkeys", json={"credential": device.register(creation)})
    assert (refused.status_code, refused.json()["detail"]) == (400, "That request has expired: try adding the passkey again")


def test_removing_a_passkey_that_is_not_there_is_not_found(api: TestClient) -> None:
    for row_id in ("not-a-uuid", str(uuid.uuid4())):
        refused = api.post(f"/api/v1/me/passkeys/{row_id}/remove")
        assert (refused.status_code, refused.json()["detail"]) == (404, "No such passkey")


def test_another_players_passkey_cannot_be_removed(api: TestClient) -> None:
    device = SoftAuthenticator(ORIGIN, "localhost")
    options = api.post("/api/v1/me/passkeys/options").json()
    api.post("/api/v1/me/passkeys", json={"credential": device.register(options)})
    [passkey] = api.get("/api/v1/me/passkeys").json()["passkeys"]
    api.cookies.clear()
    api.post("/api/v1/players", json={"name": "Bob", "password": PASSWORD})
    assert api.post(f"/api/v1/me/passkeys/{passkey['id']}/remove").status_code == 404


def test_repeated_failed_passkey_sign_ins_are_slowed_down(api: TestClient) -> None:
    stranger = SoftAuthenticator(ORIGIN, "localhost")
    codes = []
    for _ in range(4):
        options = api.post("/api/v1/passkeys/options").json()
        answer = api.post("/api/v1/passkeys/sign-in", json={"credential": stranger.sign_in(options)})
        codes.append(answer.status_code)
    assert codes == [401, 401, 401, 429]
    assert int(answer.headers["retry-after"]) > 0

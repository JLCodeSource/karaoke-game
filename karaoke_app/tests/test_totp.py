"""Signing in with an authenticator app (TOTP), against a real Postgres (skipped without TEST_DATABASE_URL)."""

import asyncio
import importlib
import re
import secrets
import time
from collections.abc import Iterator

import pyotp
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from db import make_engine
from players_routes import LoginLimiter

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
    monkeypatch.setattr(importlib.import_module("players_routes"), "limiter", LoginLimiter(limit=5))
    with TestClient(importlib.import_module("main").app, base_url="http://game.test") as client:
        client.post("/api/v1/players", json={"name": "Ann", "password": PASSWORD})
        yield client


def code_for(secret: str, offset_steps: int = 0) -> str:
    return pyotp.TOTP(secret).at(time.time() + offset_steps * 30)


def switch_on(api: TestClient) -> str:
    setup = api.post("/api/v1/me/totp").json()
    assert setup["uri"].startswith("otpauth://totp/Karaoke:Ann?secret=")
    assert setup["qr_svg"].startswith("<svg")
    assert api.get("/api/v1/me/totp").json() == {"state": "pending"}
    assert api.post("/api/v1/me/totp/confirm", json={"code": code_for(setup["secret"])}).json() == {"state": "on"}
    secret: str = setup["secret"]
    return secret


def test_the_qr_scales_to_whatever_box_the_page_gives_it(api: TestClient) -> None:
    svg = api.post("/api/v1/me/totp").json()["qr_svg"]
    tag = svg[: svg.index(">")]
    assert 'viewBox="0 0 ' in tag
    assert " width=" not in tag
    assert " height=" not in tag
    box = re.search(r'viewBox="0 0 (\d+) (\d+)"', tag)
    assert box
    assert box.group(1) == box.group(2)
    # segno's quiet zone stays: the first dark module sits four modules in, not at the edge
    assert re.search(r' d="M4 4', svg)


def test_setting_up_needs_a_right_code(api: TestClient) -> None:
    assert api.get("/api/v1/me/totp").json() == {"state": "off"}
    setup = api.post("/api/v1/me/totp").json()
    assert (
        api.post(
            "/api/v1/me/totp/confirm", json={"code": "000000" if code_for(setup["secret"]) != "000000" else "111111"}
        ).status_code
        == 400
    )
    assert api.get("/api/v1/me/totp").json() == {"state": "pending"}
    assert api.post("/api/v1/me/totp/confirm", json={"code": code_for(setup["secret"])}).status_code == 200


def test_signing_in_then_needs_a_code_after_the_password(api: TestClient) -> None:
    secret = switch_on(api)
    api.delete("/api/v1/sessions")
    asked = api.post("/api/v1/sessions", json={"name": "Ann", "password": PASSWORD})
    assert asked.status_code == 401
    assert asked.json()["detail"]["code_required"] is True
    wrong_pw = api.post("/api/v1/sessions", json={"name": "Ann", "password": "not the password"})
    assert wrong_pw.json() == {"detail": "Wrong name or password"}, "no hint about the app before the password is right"
    ok = api.post("/api/v1/sessions", json={"name": "Ann", "password": PASSWORD, "code": code_for(secret, 1)})
    assert ok.status_code == 200, "the next code is accepted too (clocks drift)"


def test_a_code_cannot_be_used_twice(api: TestClient) -> None:
    secret = switch_on(api)
    api.delete("/api/v1/sessions")
    code = code_for(secret, 1)
    assert api.post("/api/v1/sessions", json={"name": "Ann", "password": PASSWORD, "code": code}).status_code == 200
    api.delete("/api/v1/sessions")
    again = api.post("/api/v1/sessions", json={"name": "Ann", "password": PASSWORD, "code": code})
    assert again.status_code == 401
    assert again.json()["detail"]["message"] == "Wrong or used code"


def test_wrong_codes_count_towards_the_limit(api: TestClient) -> None:
    switch_on(api)
    api.delete("/api/v1/sessions")
    for _ in range(5):
        api.post("/api/v1/sessions", json={"name": "Ann", "password": PASSWORD, "code": "12345x"})
    assert api.post("/api/v1/sessions", json={"name": "Ann", "password": PASSWORD, "code": "123456"}).status_code == 429


def test_switching_off_needs_a_code(api: TestClient) -> None:
    secret = switch_on(api)
    assert api.post("/api/v1/me/totp/remove", json={"code": "abc"}).status_code == 400
    assert api.post("/api/v1/me/totp/remove", json={"code": code_for(secret, 1)}).json() == {"state": "off"}
    api.delete("/api/v1/sessions")
    assert api.post("/api/v1/sessions", json={"name": "Ann", "password": PASSWORD}).status_code == 200


def test_the_app_settings_need_a_signed_in_player(api: TestClient) -> None:
    api.delete("/api/v1/sessions")
    assert api.get("/api/v1/me/totp").status_code == 401
    assert api.post("/api/v1/me/totp").status_code == 401


def test_wrong_confirm_codes_are_slowed_down_and_a_right_one_then_waits(api: TestClient) -> None:
    setup = api.post("/api/v1/me/totp").json()
    wrong = "000000" if code_for(setup["secret"]) != "000000" else "111111"
    under = [api.post("/api/v1/me/totp/confirm", json={"code": wrong}).status_code for _ in range(4)]
    assert under == [400] * 4, "under the limit a wrong code is just wrong"

    assert api.post("/api/v1/me/totp/confirm", json={"code": wrong}).status_code == 400
    over = api.post("/api/v1/me/totp/confirm", json={"code": code_for(setup["secret"])})
    assert over.status_code == 429, "even the right code waits"
    assert int(over.headers["Retry-After"]) >= 1
    assert api.get("/api/v1/me/totp").json() == {"state": "pending"}


def test_wrong_remove_codes_are_slowed_down_and_a_right_one_then_waits(api: TestClient) -> None:
    secret = switch_on(api)
    under = [api.post("/api/v1/me/totp/remove", json={"code": "12345x"}).status_code for _ in range(4)]
    assert under == [400] * 4

    assert api.post("/api/v1/me/totp/remove", json={"code": "12345x"}).status_code == 400
    over = api.post("/api/v1/me/totp/remove", json={"code": code_for(secret, 1)})
    assert over.status_code == 429, "even the right code waits"
    assert int(over.headers["Retry-After"]) >= 1
    assert api.get("/api/v1/me/totp").json() == {"state": "on"}

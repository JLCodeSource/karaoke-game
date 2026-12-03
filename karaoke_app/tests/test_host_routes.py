"""Hosts over HTTP: which sign-ins give a host session (karaoke-players-host-role; docs/security/hosts.md).

Real Postgres. A host session is one started with a second factor: the authenticator code or a passkey.
"""

import asyncio
import importlib
import secrets
import time
from collections.abc import Awaitable, Callable, Iterator

import pyotp
import pytest
from fastapi.testclient import TestClient
from soft_authenticator import SoftAuthenticator
from sqlalchemy import text

from db import make_engine, make_sessions
from players import Accounts, PlayerInfo
from players_routes import COOKIE, LoginLimiter

PASSWORD = secrets.token_urlsafe(16)  # a fresh one each run: nothing secret in the source
ORIGIN = "http://localhost"

type OnAccounts = Callable[[Callable[[Accounts], Awaitable[object]]], object]


@pytest.fixture
def api(database_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    async def wipe() -> None:
        engine = make_engine(database_url)
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE players CASCADE"))
        await engine.dispose()

    asyncio.run(wipe())
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setattr(importlib.import_module("players_routes"), "limiter", LoginLimiter(limit=50))
    with TestClient(importlib.import_module("main").app, base_url=ORIGIN) as client:
        yield client


@pytest.fixture
def accounts(database_url: str) -> OnAccounts:
    """Run some work on Accounts with an engine of its own (the app's belongs to the test client's event loop)."""

    def run(work: Callable[[Accounts], Awaitable[object]]) -> object:
        async def go() -> object:
            engine = make_engine(database_url)
            try:
                return await work(Accounts(make_sessions(engine)))
            finally:
                await engine.dispose()

        return asyncio.run(go())

    return run


class App:
    """An authenticator app: codes for the next few time steps, each usable once."""

    def __init__(self, secret: str) -> None:
        self.totp = pyotp.TOTP(secret)
        self.step = int(time.time() // 30) - 1  # the server accepts the step before, this one and the next

    def code(self) -> str:
        code = self.totp.at(self.step * 30)
        self.step += 1
        return code


def register(api: TestClient, name: str) -> None:
    created = api.post("/api/v1/players", json={"name": name, "password": PASSWORD})
    assert created.status_code == 201, created.text


def turn_on_app(api: TestClient) -> App:
    app = App(api.post("/api/v1/me/totp").json()["secret"])
    assert api.post("/api/v1/me/totp/confirm", json={"code": app.code()}).status_code == 200
    return app


def sign_in(api: TestClient, name: str, code: str | None = None) -> None:
    api.cookies.clear()
    signed_in = api.post("/api/v1/sessions", json={"name": name, "password": PASSWORD, "code": code})
    assert signed_in.status_code == 200, signed_in.text


def host_now(api: TestClient, accounts: OnAccounts) -> PlayerInfo | None:
    """Who this browser's session is a host session for, if anyone."""
    token = api.cookies.get(COOKIE)
    found = accounts(lambda a: a.host_for(token))
    assert found is None or isinstance(found, PlayerInfo)
    return found


def make_host(accounts: OnAccounts, name: str) -> None:
    accounts(lambda a: a.make_host(name))


def test_signing_in_with_the_app_code_gives_a_host_session(api: TestClient, accounts: OnAccounts) -> None:
    register(api, "Ann")
    app = turn_on_app(api)
    make_host(accounts, "Ann")
    assert host_now(api, accounts) is None, "the session made at sign-up had no second factor"
    sign_in(api, "Ann", app.code())
    host = host_now(api, accounts)
    assert host is not None
    assert host.name == "Ann"


def test_signing_in_with_a_passkey_gives_a_host_session(api: TestClient, accounts: OnAccounts) -> None:
    register(api, "Ann")
    device = SoftAuthenticator(ORIGIN, "localhost")
    options = api.post("/api/v1/me/passkeys/options").json()
    assert api.post("/api/v1/me/passkeys", json={"credential": device.register(options)}).status_code == 200
    make_host(accounts, "Ann")
    sign_in(api, "Ann")
    assert host_now(api, accounts) is None, "a password alone is not enough for a host"
    api.cookies.clear()
    options = api.post("/api/v1/passkeys/options").json()
    assert api.post("/api/v1/passkeys/sign-in", json={"credential": device.sign_in(options)}).status_code == 200
    assert host_now(api, accounts) is not None

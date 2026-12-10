"""The app over HTTP on a real Postgres, with a frozen clock for authenticator codes, and the sign-up and sign-in steps.

Registered as a plugin in conftest.py, so its fixtures (``api``, ``accounts``, ``clock``) are found by name.
"""

import asyncio
import importlib
import secrets
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass

import pyotp
import pytest
from fakes import FakeStorage
from fastapi.testclient import TestClient
from sqlalchemy import text

from db import make_engine, make_sessions
from players import Accounts
from players_routes import LoginLimiter

PASSWORD = secrets.token_urlsafe(16)  # a fresh one each run: nothing secret in the source
ORIGIN = "http://localhost"

type OnAccounts = Callable[[Callable[[Accounts], Awaitable[object]]], object]


@dataclass
class FrozenClock:
    """The server's clock in these tests: it moves only when a test moves it."""

    now: float = 1_800_000_015.0  # a quarter of the way into a 30 s step

    def __call__(self) -> float:
        return self.now


CLOCK = FrozenClock()


@pytest.fixture
def clock() -> FrozenClock:
    CLOCK.now = FrozenClock.now  # each test starts at the same moment
    return CLOCK


@pytest.fixture
def api(database_url: str, monkeypatch: pytest.MonkeyPatch, clock: FrozenClock) -> Iterator[TestClient]:
    async def wipe() -> None:
        engine = make_engine(database_url)
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE players, songs CASCADE"))  # songs: and so the queue
        await engine.dispose()

    asyncio.run(wipe())
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setattr(importlib.import_module("players_routes"), "limiter", LoginLimiter(limit=50))
    monkeypatch.setattr(importlib.import_module("deps"), "MinioClient", FakeStorage)  # the script routes need a store
    with TestClient(importlib.import_module("main").app, base_url=ORIGIN) as client:
        importlib.import_module("main").app.state.accounts.clock = clock  # codes are checked against the frozen clock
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
    """An authenticator app on the frozen clock: each code is for a new step, so it is current and never reused."""

    def __init__(self, secret: str, clock: FrozenClock = CLOCK) -> None:
        self.totp = pyotp.TOTP(secret)
        self.clock = clock

    def code(self) -> str:
        self.clock.now += 30  # the next step: the server takes it and has not seen it
        return self.totp.at(self.clock.now)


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

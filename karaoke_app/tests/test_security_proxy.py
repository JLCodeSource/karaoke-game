"""Sign-in limits behind the Caddy proxy: each client is limited by its own address, and only the trusted proxy may say
what that address is (real Postgres; skipped without it). See docs/security/sessions-passkeys.md."""

import asyncio
import importlib
import runpy
import secrets
from collections.abc import Iterator

import pytest
import uvicorn
from fastapi.testclient import TestClient
from sqlalchemy import text

from db import make_engine
from players_routes import LoginLimiter

PASSWORD = secrets.token_urlsafe(16)  # a fresh one each run: nothing secret in the source
LIMIT = 3
CADDY = ("172.18.0.2", 41000)  # the proxy, on the compose network
LAN_ATTACKER = ("203.0.113.9", 41000)  # talks to the app directly, not through the proxy
ANN_ADDRESS = "192.168.1.20"
BOB_ADDRESS = "192.168.1.21"
SIGN_IN = "/api/v1/sessions"


@pytest.fixture
def served(database_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """The app as uvicorn serves it (its proxy-header handling is wrapped around the app by uvicorn, not by the app)."""
    asyncio.run(_empty_players(database_url))
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.delenv("TRUSTED_PROXIES", raising=False)
    limiter = LoginLimiter(limit=LIMIT)
    for module in ("players_routes", "passkeys_routes"):  # passkeys_routes imported the limiter by name
        monkeypatch.setattr(importlib.import_module(module), "limiter", limiter)
    main = importlib.import_module("main")
    config = uvicorn.Config(main.app, **main.uvicorn_options())
    config.load()
    with TestClient(config.loaded_app, base_url="http://game.test", client=CADDY) as client:
        yield client


async def _empty_players(database_url: str) -> None:
    engine = make_engine(database_url)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE players CASCADE"))
    await engine.dispose()


def wrong_guess(client: TestClient, address: str | None, name: str = "Nobody") -> int:
    headers = {"X-Forwarded-For": address} if address else {}
    return client.post(SIGN_IN, json={"name": name, "password": "a wrong guess"}, headers=headers).status_code


def test_two_clients_behind_the_proxy_are_limited_separately(served: TestClient) -> None:
    assert served.post("/api/v1/players", json={"name": "Bob", "password": PASSWORD}).status_code == 201
    served.cookies.clear()
    for n in range(LIMIT):
        assert wrong_guess(served, ANN_ADDRESS, f"Guess{n}") == 401
    assert wrong_guess(served, ANN_ADDRESS, "Guess9") == 429, "Ann's address is locked"
    assert wrong_guess(served, BOB_ADDRESS, "Guess8") == 401, "Bob's address is not"
    signed_in = served.post(SIGN_IN, json={"name": "Bob", "password": PASSWORD}, headers={"X-Forwarded-For": BOB_ADDRESS})
    assert signed_in.status_code == 200


def test_a_client_that_is_not_the_proxy_cannot_dodge_the_limit_with_a_forged_address(served: TestClient) -> None:
    with TestClient(served.app, base_url="http://game.test", client=LAN_ATTACKER) as direct:
        for n in range(LIMIT):
            assert wrong_guess(direct, f"10.9.8.{n}", f"Guess{n}") == 401
        assert wrong_guess(direct, "10.9.8.99", "Guess9") == 429, "a new forged address each time did not help"


def test_a_client_that_is_not_the_proxy_cannot_lock_out_someone_else_with_their_address(served: TestClient) -> None:
    with TestClient(served.app, base_url="http://game.test", client=LAN_ATTACKER) as direct:
        for n in range(LIMIT):
            assert wrong_guess(direct, ANN_ADDRESS, f"Guess{n}") == 401
        assert wrong_guess(direct, ANN_ADDRESS, "Guess9") == 429
    assert wrong_guess(served, ANN_ADDRESS, "Guess8") == 401, "Ann, through the proxy, is not locked"


def test_the_default_trusts_the_compose_network_and_nothing_wider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TRUSTED_PROXIES", raising=False)
    assert importlib.import_module("main").uvicorn_options()["forwarded_allow_ips"] == "172.16.0.0/12"


def test_the_trusted_proxies_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRUSTED_PROXIES", "172.20.0.5, 10.1.0.0/16")
    assert importlib.import_module("main").uvicorn_options()["forwarded_allow_ips"] == "172.20.0.5,10.1.0.0/16"


@pytest.mark.parametrize("trusted", ["*", "172.20.0.5,*", ""])
def test_trusting_every_address_is_refused(monkeypatch: pytest.MonkeyPatch, trusted: str) -> None:
    monkeypatch.setenv("TRUSTED_PROXIES", trusted)
    with pytest.raises(ValueError, match="TRUSTED_PROXIES"):
        importlib.import_module("main").uvicorn_options()


def test_running_main_starts_uvicorn_with_those_options(monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[dict[str, object]] = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **options: started.append({"app": app, **options}))
    monkeypatch.delenv("TRUSTED_PROXIES", raising=False)
    runpy.run_module("main", run_name="__main__")
    assert started == [{"app": "main:app", **importlib.import_module("main").uvicorn_options()}]

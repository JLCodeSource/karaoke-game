"""Security of player sign-in: session cookies, cross-site requests, rate limits, session lifetime and rotation,
guest claiming and password hashing (real Postgres; skipped without it). See docs/security/sessions-passkeys.md."""

import asyncio
import importlib
import secrets
import uuid
from collections.abc import Awaitable, Callable, Iterator

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from soft_authenticator import SoftAuthenticator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from webauthn.helpers import bytes_to_base64url

from catalog import Catalog, SongDoc
from db import make_engine, make_sessions
from passkeys_routes import Challenges
from players import SESSION_DAYS, Accounts
from players_routes import COOKIE, LoginLimiter, same_origin

PASSWORD = secrets.token_urlsafe(16)  # a fresh one each run: nothing secret in the source
HOST = "game.test"
EVIL = {"Origin": "https://evil.example"}
CHANGES = {"POST", "PUT", "PATCH", "DELETE"}


@pytest.fixture
def song_id(database_url: str) -> str:
    song = str(uuid.uuid4())

    async def seed() -> None:
        engine = make_engine(database_url)
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE songs, players CASCADE"))
        await Catalog(make_sessions(engine)).add(song, SongDoc(title="Paper Lanterns", artist="The Invented Band"))
        await engine.dispose()

    asyncio.run(seed())
    return song


@pytest.fixture
def api(database_url: str, song_id: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    del song_id  # seeded (and the tables emptied) before the app starts
    monkeypatch.setenv("DATABASE_URL", database_url)
    limiter = LoginLimiter(limit=3)
    for module in ("players_routes", "passkeys_routes"):  # passkeys_routes imported the limiter by name
        monkeypatch.setattr(importlib.import_module(module), "limiter", limiter)
    with TestClient(importlib.import_module("main").app, base_url=f"http://{HOST}") as client:
        yield client


def on_database[T](database_url: str, work: Callable[[AsyncEngine], Awaitable[T]]) -> T:
    """Run ``work`` against its own engine (the app's engine belongs to the test client's event loop)."""

    async def go() -> T:
        engine = make_engine(database_url)
        try:
            return await work(engine)
        finally:
            await engine.dispose()

    return asyncio.run(go())


def register(api: TestClient, name: str = "Ann", **headers: str) -> str:
    """Create a player (signed in at once) and return the Set-Cookie header."""
    created = api.post("/api/v1/players", json={"name": name, "password": PASSWORD}, headers=headers)
    assert created.status_code == 201, created.text
    return created.headers["set-cookie"]


# --- session cookies ----------------------------------------------------------------------------------------------


def test_the_session_cookie_is_http_only(api: TestClient) -> None:
    assert "httponly" in register(api).lower(), "page scripts must not read the session"


def test_the_session_cookie_is_same_site_lax(api: TestClient) -> None:
    assert "samesite=lax" in register(api).lower(), "other sites' requests carry no session"


def test_the_session_cookie_is_secure_over_https_only(api: TestClient) -> None:
    assert "secure" in register(api, "Ann", **{"X-Forwarded-Proto": "https"}).lower()
    api.cookies.clear()
    assert "secure" not in register(api, "Bob").lower(), "plain HTTP: a Secure cookie would never come back"


def test_the_cookie_lives_as_long_as_the_server_session(api: TestClient) -> None:
    assert f"max-age={SESSION_DAYS * 24 * 3600}" in register(api).lower()


# --- session lifetime ---------------------------------------------------------------------------------------------


def test_an_expired_session_is_nobody(api: TestClient, database_url: str) -> None:
    register(api)
    player_id = api.get("/api/v1/me").json()["player_id"]

    async def expired(engine: AsyncEngine) -> str:
        return await Accounts(make_sessions(engine)).start_session(player_id, days=0)

    token = on_database(database_url, expired)
    api.cookies.clear()
    api.cookies.set(COOKIE, token)
    assert api.get("/api/v1/me").status_code == 401


# --- cross-site requests ------------------------------------------------------------------------------------------


def _changes(route: APIRoute) -> set[str]:
    return set(route.methods or ()) & CHANGES


def _state_changing_routes() -> list[APIRoute]:
    routers = [importlib.import_module(m).router for m in ("players_routes", "passkeys_routes")]
    return [r for router in routers for r in router.routes if isinstance(r, APIRoute) and _changes(r)]


@pytest.mark.parametrize("route", _state_changing_routes(), ids=lambda r: f"{sorted(_changes(r))[0]} {r.path}")
def test_every_state_changing_route_refuses_another_site(api: TestClient, route: APIRoute) -> None:
    assert any(d.call is same_origin for d in route.dependant.dependencies), "same_origin guards it"
    register(api)
    path = route.path.replace("{row_id}", str(uuid.uuid4()))
    for method in _changes(route):
        refused = api.request(method, path, json={}, headers=EVIL)
        assert (refused.status_code, refused.json()) == (403, {"detail": "Requests from other sites are not accepted"})


# --- rate limits --------------------------------------------------------------------------------------------------


def test_password_sign_in_is_rate_limited(api: TestClient) -> None:
    register(api)
    api.cookies.clear()
    for _ in range(3):
        assert api.post("/api/v1/sessions", json={"name": "Ann", "password": "a wrong guess"}).status_code == 401
    blocked = api.post("/api/v1/sessions", json={"name": "Ann", "password": PASSWORD})
    assert blocked.status_code == 429, "even the right password waits"
    assert int(blocked.headers["retry-after"]) > 0


# --- passwords ----------------------------------------------------------------------------------------------------


def test_passwords_are_stored_as_argon2id(api: TestClient, database_url: str) -> None:
    register(api)

    async def stored(engine: AsyncEngine) -> list[str]:
        async with engine.connect() as conn:
            return list((await conn.execute(text("SELECT secret FROM credentials WHERE kind = 'password'"))).scalars())

    [secret] = on_database(database_url, stored)
    assert secret.startswith("$argon2id$")
    assert PASSWORD not in secret


# --- guest claiming -----------------------------------------------------------------------------------------------


def test_claiming_a_guest_moves_only_unclaimed_scores_and_never_signs_in(api: TestClient, song_id: str) -> None:
    guest = api.post("/api/v1/guest-performances", json={"song_id": song_id, "name": "Dee", "score": 70})
    token = guest.json()["claim_token"]
    assert api.post("/api/v1/me/claim", json={"claim_token": token}).status_code == 401, "a guest token is no session"

    register(api, "Ann")
    ann = api.get("/api/v1/me").json()
    api.post("/api/v1/performances", json={"song_id": song_id, "score": 80})
    claimed = api.post("/api/v1/me/claim", json={"claim_token": token})
    assert claimed.json() == {"claimed": 1}
    assert "set-cookie" not in claimed.headers, "claiming does not change who is signed in"

    api.cookies.clear()
    register(api, "Bob")
    assert api.post("/api/v1/me/claim", json={"claim_token": token}).json() == {"claimed": 0}, "already Ann's"
    assert api.get("/api/v1/me").json()["name"] == "Bob"
    board = api.get(f"/api/v1/songs/{song_id}/leaderboard").json()["entries"]
    assert {e["name"] for e in board} == {ann["name"]}, "Bob took nothing of Ann's"


# --- session rotation ---------------------------------------------------------------------------------------------


def test_signing_in_rotates_the_session_and_ends_the_one_it_replaces(api: TestClient) -> None:
    register(api)
    planted = api.cookies[COOKIE]  # a token someone else may know (a shared screen, a fixed cookie)
    signed_in = api.post("/api/v1/sessions", json={"name": "Ann", "password": PASSWORD})
    assert signed_in.status_code == 200
    fresh = api.cookies[COOKIE]
    assert fresh != planted, "a new token on every sign-in"
    api.cookies.clear()
    api.cookies.set(COOKIE, planted)
    assert api.get("/api/v1/me").status_code == 401, "the replaced session no longer works"


def test_creating_an_account_ends_the_session_the_browser_had(api: TestClient) -> None:
    register(api, "Ann")
    ann_token = api.cookies[COOKIE]
    register(api, "Bob")
    api.cookies.clear()
    api.cookies.set(COOKIE, ann_token)
    assert api.get("/api/v1/me").status_code == 401, "Ann's session on this browser ended when Bob signed in"


# --- passkey attempts ---------------------------------------------------------------------------------------------


def test_passkey_sign_in_is_rate_limited(api: TestClient) -> None:
    stranger = SoftAuthenticator(f"http://{HOST}", HOST)
    for _ in range(3):
        options = api.post("/api/v1/passkeys/options").json()
        refused = api.post("/api/v1/passkeys/sign-in", json={"credential": stranger.sign_in(options)})
        assert refused.status_code == 401
    options = api.post("/api/v1/passkeys/options").json()
    blocked = api.post("/api/v1/passkeys/sign-in", json={"credential": stranger.sign_in(options)})
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) > 0


def test_unanswered_passkey_challenges_cannot_fill_the_memory() -> None:
    challenges = Challenges()
    first = bytes_to_base64url(challenges.issue("sign-in"))
    for _ in range(10_500):  # anyone may ask for options, and nobody has to answer them
        challenges.issue("sign-in")
    assert challenges.take(first, "sign-in") is None, "the oldest unanswered challenges are dropped"


# --- limiter memory -----------------------------------------------------------------------------------------------


def test_the_limiter_remembers_only_names_that_failed() -> None:
    limiter = LoginLimiter(limit=2)
    for n in range(1_000):  # anyone may try any name, and most were never failures worth remembering
        assert limiter.retry_after(f"name:nobody{n}") is None
    assert limiter._failures == {}  # noqa: SLF001 - what it holds is the point


def test_the_limiter_forgets_a_key_once_its_failures_age_out() -> None:
    now = [0.0]
    limiter = LoginLimiter(limit=2, window=60, clock=lambda: now[0])
    limiter.failed("name:ann")
    now[0] = 61
    assert limiter.retry_after("name:ann") is None
    assert limiter._failures == {}  # noqa: SLF001 - what it holds is the point


# --- session housekeeping -----------------------------------------------------------------------------------------


def test_expired_sessions_are_removed_when_the_next_one_starts(api: TestClient, database_url: str) -> None:
    register(api)
    player_id = api.get("/api/v1/me").json()["player_id"]

    async def start_expired_then_a_live_one(engine: AsyncEngine) -> int:
        accounts = Accounts(make_sessions(engine))
        await accounts.start_session(player_id, days=0)
        await accounts.start_session(player_id)
        async with engine.connect() as conn:
            return int(
                (await conn.execute(text("SELECT count(*) FROM player_sessions WHERE expires_at <= now()"))).scalar_one()
            )

    assert on_database(database_url, start_expired_then_a_live_one) == 0, "dead rows would pile up for ever"

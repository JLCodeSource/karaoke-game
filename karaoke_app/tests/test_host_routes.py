"""Hosts over HTTP: which sign-ins give a host session (karaoke-players-host-role; docs/security/hosts.md).

Real Postgres. A host session is one started with a second factor: the authenticator code or a passkey.
"""

import asyncio
import importlib
import secrets
import time
import uuid
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass
from datetime import datetime

import pyotp
import pytest
from conftest import API_KEY, HOST_SESSION
from fakes import FakeStorage
from fastapi.testclient import TestClient
from soft_authenticator import SoftAuthenticator
from sqlalchemy import text

from catalog import Catalog, SongDoc
from db import make_engine, make_sessions
from players import Accounts, PlayerInfo
from players_routes import COOKIE, LoginLimiter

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


def test_the_first_code_still_works_when_the_step_changes_before_it_is_sent(api: TestClient, clock: FrozenClock) -> None:
    """At a 30 s boundary the code the app made a moment ago must still be one the server takes."""
    register(api, "Ann")
    app = App(api.post("/api/v1/me/totp").json()["secret"], clock)
    clock.now += 30  # the server's step moves on between making the code and sending it
    assert api.post("/api/v1/me/totp/confirm", json={"code": app.code()}).status_code == 200


def add_passkey(api: TestClient) -> SoftAuthenticator:
    device = SoftAuthenticator(ORIGIN, "localhost")
    options = api.post("/api/v1/me/passkeys/options").json()
    assert api.post("/api/v1/me/passkeys", json={"credential": device.register(options)}).status_code == 200
    return device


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
    device = add_passkey(api)
    make_host(accounts, "Ann")
    sign_in(api, "Ann")
    assert host_now(api, accounts) is None, "a password alone is not enough for a host"
    api.cookies.clear()
    options = api.post("/api/v1/passkeys/options").json()
    assert api.post("/api/v1/passkeys/sign-in", json={"credential": device.sign_in(options)}).status_code == 200
    assert host_now(api, accounts) is not None


# --- what a host session opens -------------------------------------------------------------------------------------
# A key route answers 422 to this nonsense body once its guard lets the request through, and 401 when it does not.
SONG = "00000000-0000-4000-8000-000000000001"
KEY_ROUTE = ("PUT", f"/api/v1/songs/{SONG}/stems/active")  # a script route: the batch runner chooses stems
NONSENSE = {"option": ["nonsense"]}


def call_key_route(api: TestClient, **headers: str) -> int:
    return api.request(*KEY_ROUTE, json=NONSENSE, headers=headers).status_code


def signed_in_host(api: TestClient, accounts: OnAccounts, name: str = "Ann") -> App:
    """A host, signed in on this browser with the authenticator code."""
    register(api, name)
    app = turn_on_app(api)
    make_host(accounts, name)
    sign_in(api, name, app.code())
    return app


def test_a_host_session_opens_the_key_routes(api: TestClient, accounts: OnAccounts) -> None:
    signed_in_host(api, accounts)
    assert call_key_route(api) == 422


def test_a_host_session_works_without_a_configured_key(
    api: TestClient, accounts: OnAccounts, monkeypatch: pytest.MonkeyPatch
) -> None:
    signed_in_host(api, accounts)
    monkeypatch.delenv("KARAOKE_API_KEY")
    assert call_key_route(api) == 422


def host_signed_in_by_password_only(api: TestClient, accounts: OnAccounts, name: str = "Ann") -> None:
    """A host with a passkey and no app, signed in with the password alone (which that allows)."""
    register(api, name)
    add_passkey(api)
    make_host(accounts, name)
    sign_in(api, name)


def test_a_password_only_session_of_a_host_does_not(api: TestClient, accounts: OnAccounts) -> None:
    host_signed_in_by_password_only(api, accounts)
    assert call_key_route(api) == 401


def test_a_player_who_is_not_a_host_is_refused(api: TestClient) -> None:
    register(api, "Bob")
    app = turn_on_app(api)
    sign_in(api, "Bob", app.code())
    assert call_key_route(api) == 401


def test_a_player_who_is_not_a_host_cannot_edit_lyric_lines(api: TestClient, accounts: OnAccounts) -> None:
    """The lyric-line editor saves through a host-only route: a signed-in player with a second factor is not enough."""
    lines = {"lines": [{"text": "Not yours to change", "start": 1.0, "duration": 1.0}]}
    path = f"/api/v1/songs/{SONG}/lyric-lines"
    register(api, "Bob")
    sign_in(api, "Bob", turn_on_app(api).code())
    assert api.put(path, json=lines).status_code == 401
    api.cookies.clear()
    signed_in_host(api, accounts, "Ann")
    assert api.put(path, json=lines).status_code == 404, "a host gets past the guard (to a song that is not there)"


def test_another_sites_page_cannot_use_a_host_session(api: TestClient, accounts: OnAccounts) -> None:
    signed_in_host(api, accounts)
    assert call_key_route(api, Origin="http://evil.example") == 403
    assert call_key_route(api, **{"Sec-Fetch-Site": "cross-site"}) == 403


def test_a_wrong_key_is_refused_even_with_a_host_session(api: TestClient, accounts: OnAccounts) -> None:
    signed_in_host(api, accounts)
    assert call_key_route(api, **{"X-API-Key": "wrong"}) == 401, "a key that is sent is checked, never skipped"


def test_the_api_key_still_opens_the_key_routes(api: TestClient) -> None:
    assert call_key_route(api, **{"X-API-Key": API_KEY}) == 422


# --- granting and revoking hosts -----------------------------------------------------------------------------------


def signed_out_player_with_app(api: TestClient, name: str) -> None:
    """A player who could be made a host (their authenticator app is on), not signed in on this browser."""
    register(api, name)
    turn_on_app(api)
    api.cookies.clear()


def host_names(api: TestClient, **headers: str) -> list[str]:
    return [host["name"] for host in api.get("/api/v1/hosts", headers=headers).json()["hosts"]]


def test_the_api_key_no_longer_makes_a_host(api: TestClient) -> None:
    """Only the scripts' routes take the key: the first host is made with host_cli (karaoke-security-api-key-scope)."""
    signed_out_player_with_app(api, "Ann")
    refused = api.post("/api/v1/hosts", json={"name": "ann"}, headers={"X-API-Key": API_KEY})
    assert refused.status_code == 401, refused.text
    assert host_names(api, **HOST_SESSION) == []


def test_a_host_grants_and_revokes_another_host(api: TestClient, accounts: OnAccounts) -> None:
    signed_out_player_with_app(api, "Bob")
    signed_in_host(api, accounts, "Ann")
    bob = api.post("/api/v1/hosts", json={"name": "Bob"})
    assert bob.status_code == 201, bob.text
    assert host_names(api) == ["Ann", "Bob"]
    assert api.delete(f"/api/v1/hosts/{bob.json()['player_id']}").status_code == 204
    assert host_names(api) == ["Ann"]
    assert api.delete(f"/api/v1/hosts/{bob.json()['player_id']}").status_code == 404, "no longer a host"


def test_only_a_player_with_a_second_factor_can_be_made_a_host(api: TestClient) -> None:
    register(api, "Bob")
    api.cookies.clear()
    refused = api.post("/api/v1/hosts", json={"name": "Bob"}, headers=HOST_SESSION)
    assert refused.status_code == 409
    assert "authenticator" in refused.json()["detail"]


def test_an_unknown_name_cannot_be_made_a_host(api: TestClient) -> None:
    assert api.post("/api/v1/hosts", json={"name": "Nobody"}, headers=HOST_SESSION).status_code == 404


# --- the audit log -------------------------------------------------------------------------------------------------


def host_actions(api: TestClient, **headers: str) -> list[dict[str, str | None]]:
    listed = api.get("/api/v1/host-actions", headers=headers)
    assert listed.status_code == 200, listed.text
    actions: list[dict[str, str | None]] = listed.json()["actions"]
    return actions


def test_a_hosts_change_is_logged_with_who_what_and_when(api: TestClient, accounts: OnAccounts) -> None:
    signed_in_host(api, accounts)
    before = time.time()
    call_key_route(api)
    newest = host_actions(api)[0]
    assert (newest["actor"], newest["action"], newest["target"]) == ("Ann", f"PUT /api/v1/songs/{SONG}/stems/active", None)
    assert newest["at"] is not None
    assert datetime.fromisoformat(newest["at"]).timestamp() >= before - 1


def test_reading_is_not_logged(api: TestClient, accounts: OnAccounts) -> None:
    signed_in_host(api, accounts)
    host_names(api)
    host_actions(api)
    assert host_actions(api) == []


def test_granting_and_revoking_are_logged_with_the_player(api: TestClient) -> None:
    signed_out_player_with_app(api, "Bob")
    bob = api.post("/api/v1/hosts", json={"name": "bob"}, headers=HOST_SESSION).json()
    api.delete(f"/api/v1/hosts/{bob['player_id']}", headers=HOST_SESSION)
    logged = [(a["actor"], a["action"], a["target"]) for a in host_actions(api, **HOST_SESSION)]
    assert logged == [("Test host", "revoke host", "Bob"), ("Test host", "grant host", "Bob")], "newest first"


def me(api: TestClient) -> dict[str, object]:
    reply: dict[str, object] = api.get("/api/v1/me").json()
    return reply


def test_me_says_when_this_session_is_a_host(api: TestClient, accounts: OnAccounts) -> None:
    signed_in_host(api, accounts)
    assert me(api).get("host") is True


def test_me_says_an_ordinary_player_is_not_a_host(api: TestClient) -> None:
    register(api, "Bob")
    assert me(api).get("host") is False


def test_me_says_a_hosts_password_only_session_is_not_a_host(api: TestClient, accounts: OnAccounts) -> None:
    host_signed_in_by_password_only(api, accounts)
    assert me(api).get("host") is False


def queued_song(database_url: str) -> str:
    """A finished song in the catalog, ready to queue."""
    song_id = str(uuid.uuid4())

    async def add() -> None:
        engine = make_engine(database_url)
        try:
            await Catalog(make_sessions(engine)).add(song_id, SongDoc(title="Paper Lanterns"), status="completed")
        finally:
            await engine.dispose()

    asyncio.run(add())
    return song_id


def a_guests_turn(api: TestClient, database_url: str) -> str:
    """A turn queued by a guest's browser (this client, before it signs in as someone else)."""
    song = queued_song(database_url)
    turn = api.post("/api/v1/queue", json={"song_id": song, "singers": ["Cat"]})
    assert turn.status_code == 201, turn.text
    api.post("/api/v1/queue", json={"song_id": song, "singers": ["Dan"]})
    entry_id: str = turn.json()["entry_id"]
    return entry_id


def test_a_host_moves_and_removes_anyones_queue_turn(api: TestClient, accounts: OnAccounts, database_url: str) -> None:
    turn = a_guests_turn(api, database_url)
    signed_in_host(api, accounts)  # signing in starts from a clean browser: not the guest's
    assert api.get("/api/v1/queue").json().get("host") is True
    assert api.post(f"/api/v1/queue/{turn}/move", json={"by": 1}).status_code == 204
    assert api.delete(f"/api/v1/queue/{turn}").status_code == 204


def test_a_hosts_password_only_session_cannot_change_others_queue_turns(
    api: TestClient, accounts: OnAccounts, database_url: str
) -> None:
    turn = a_guests_turn(api, database_url)
    host_signed_in_by_password_only(api, accounts)
    assert api.get("/api/v1/queue").json().get("host") is False
    assert api.delete(f"/api/v1/queue/{turn}").status_code == 403


def test_a_hosts_queue_changes_are_logged_and_a_guests_are_not(
    api: TestClient, accounts: OnAccounts, database_url: str
) -> None:
    turn = a_guests_turn(api, database_url)
    assert api.post(f"/api/v1/queue/{turn}/move", json={"by": 1}).status_code == 204  # the guest's own turn
    signed_in_host(api, accounts)
    assert api.delete(f"/api/v1/queue/{turn}").status_code == 204
    assert [(a["actor"], a["action"]) for a in host_actions(api)] == [("Ann", f"DELETE /api/v1/queue/{turn}")]

"""The Admin page's routes (karaoke-admin-role; docs/security/hosts.md). Real Postgres.

Every one needs an administrator's second-factor session, and every change goes into the host audit log by name.
"""

import contextlib
import secrets
import uuid
from collections.abc import Iterator

import httpx2
import pytest
from fastapi.testclient import TestClient
from host_api import PASSWORD, App, OnAccounts, register, sign_in, turn_on_app
from soft_authenticator import SoftAuthenticator
from test_host_routes import add_passkey

ADMIN = "/api/v1/admin/players"
DISABLED = "This account has been disabled."
LAST_ADMIN = "This is the only administrator left: make another one first (host_cli promote-admin)."


def signed_in_admin(api: TestClient, accounts: OnAccounts, name: str = "Root") -> App:
    api.cookies.clear()
    register(api, name)
    app = turn_on_app(api)
    accounts(lambda a: a.promote_admin(name))
    sign_in(api, name, app.code())
    return app


def players(api: TestClient) -> dict[str, dict[str, object]]:
    listed = api.get(ADMIN)
    assert listed.status_code == 200, listed.text
    return {p["name"]: p for p in listed.json()["players"]}


def player_id(api: TestClient, name: str) -> str:
    return str(players(api)[name]["player_id"])


def act(api: TestClient, name: str, action: str) -> httpx2.Response:
    return api.post(f"{ADMIN}/{player_id(api, name)}/{action}")


def logged(api: TestClient) -> list[tuple[str, str, str | None]]:
    """The audit log as the Admin's browser reads it, oldest first."""
    actions = api.get("/api/v1/host-actions").json()["actions"]
    return [(a["actor"], a["action"], a["target"]) for a in reversed(actions)]


@contextlib.contextmanager
def another_browser(api: TestClient) -> Iterator[None]:
    """Work as a browser of its own inside the block; the administrator's cookie comes back afterwards."""
    admins = api.cookies.get("karaoke_session")
    assert admins is not None
    api.cookies.clear()
    try:
        yield
    finally:
        api.cookies.clear()
        api.cookies.set("karaoke_session", admins)


def other_browser(api: TestClient, name: str) -> str:
    """Sign a new player up without touching the admin's browser: their session token."""
    with another_browser(api):
        register(api, name)
        token = api.cookies.get("karaoke_session")
    assert token is not None
    return token


def me(api: TestClient, token: str) -> int:
    with another_browser(api):
        return api.get("/api/v1/me", headers={"Cookie": f"karaoke_session={token}"}).status_code


def password_sign_in(api: TestClient, name: str) -> httpx2.Response:
    api.cookies.clear()
    return api.post("/api/v1/sessions", json={"name": name, "password": PASSWORD})


def test_the_list_says_each_players_role_status_and_last_sign_in(
    api: TestClient, accounts: OnAccounts, monkeypatch: pytest.MonkeyPatch
) -> None:
    signed_in_admin(api, accounts)
    monkeypatch.setenv("SIGN_UP", "approval")
    other_browser(api, "Ann")
    listed = players(api)
    assert (listed["Root"]["role"], listed["Root"]["status"], listed["Root"]["second_factor"]) == ("admin", "active", True)
    assert (listed["Ann"]["role"], listed["Ann"]["status"], listed["Ann"]["second_factor"]) == ("player", "pending", False)
    assert listed["Ann"]["last_sign_in"] is not None


@pytest.mark.parametrize("role", ["host", "player"])
def test_only_an_administrator_gets_in(api: TestClient, accounts: OnAccounts, role: str) -> None:
    register(api, "Ann")
    app = turn_on_app(api)
    if role == "host":
        accounts(lambda a: a.make_host("Ann"))
    sign_in(api, "Ann", app.code())
    assert api.get(ADMIN).status_code == 401


def test_approving_lets_the_account_in(api: TestClient, accounts: OnAccounts, monkeypatch: pytest.MonkeyPatch) -> None:
    signed_in_admin(api, accounts)
    monkeypatch.setenv("SIGN_UP", "approval")
    other_browser(api, "Ann")
    assert act(api, "Ann", "approve").status_code == 204
    assert players(api)["Ann"]["status"] == "active"
    assert act(api, "Ann", "approve").status_code == 409
    assert logged(api) == [("Root", "approve account", "Ann")]


def test_refusing_deletes_a_waiting_account_and_no_other(
    api: TestClient, accounts: OnAccounts, monkeypatch: pytest.MonkeyPatch
) -> None:
    signed_in_admin(api, accounts)
    monkeypatch.setenv("SIGN_UP", "approval")
    token = other_browser(api, "Ann")
    assert act(api, "Ann", "refuse").status_code == 204
    assert "Ann" not in players(api)
    assert me(api, token) == 401
    assert act(api, "Root", "refuse").status_code == 409
    assert logged(api) == [("Root", "refuse account", "Ann")]


def test_a_disabled_account_is_signed_out_and_cannot_sign_in(api: TestClient, accounts: OnAccounts) -> None:
    app = signed_in_admin(api, accounts)
    token = other_browser(api, "Ann")
    assert act(api, "Ann", "disable").status_code == 204
    assert players(api)["Ann"]["status"] == "disabled"
    assert me(api, token) == 401
    refused = password_sign_in(api, "Ann")
    assert (refused.status_code, refused.json()["detail"]) == (403, DISABLED)
    sign_in(api, "Root", app.code())
    assert act(api, "Ann", "enable").status_code == 204
    assert password_sign_in(api, "Ann").status_code == 200
    sign_in(api, "Root", app.code())
    assert logged(api) == [("Root", "disable account", "Ann"), ("Root", "enable account", "Ann")]


def test_the_last_administrator_cannot_be_disabled(api: TestClient, accounts: OnAccounts) -> None:
    signed_in_admin(api, accounts)
    refused = act(api, "Root", "disable")
    assert (refused.status_code, refused.json()["detail"]) == (409, LAST_ADMIN)
    assert players(api)["Root"]["status"] == "active"


def test_an_unknown_account_is_not_found(api: TestClient, accounts: OnAccounts) -> None:
    signed_in_admin(api, accounts)
    for action in ("approve", "refuse", "disable", "enable"):
        assert api.post(f"{ADMIN}/{uuid.uuid4()}/{action}").status_code == 404, action


def test_a_disabled_accounts_passkey_is_refused(api: TestClient, accounts: OnAccounts) -> None:
    register(api, "Ann")
    options = api.post("/api/v1/me/passkeys/options").json()
    device = SoftAuthenticator("http://localhost", "localhost")
    assert api.post("/api/v1/me/passkeys", json={"credential": device.register(options)}).status_code == 200
    signed_in_admin(api, accounts, secrets.token_hex(4))
    assert act(api, "Ann", "disable").status_code == 204
    api.cookies.clear()
    challenge = api.post("/api/v1/passkeys/options").json()
    refused = api.post("/api/v1/passkeys/sign-in", json={"credential": device.sign_in(challenge)})
    assert (refused.status_code, refused.json()["detail"]) == (403, DISABLED)


def roles(api: TestClient) -> dict[str, object]:
    return {name: p["role"] for name, p in players(api).items()}


def host_player(api: TestClient, name: str) -> str:
    """A player with a passkey (so they may take a role), signed up in another browser: their session token."""
    with another_browser(api):
        register(api, name)
        add_passkey(api)
        token = api.cookies.get("karaoke_session")
    assert token is not None
    return token


def test_making_and_removing_a_host(api: TestClient, accounts: OnAccounts) -> None:
    signed_in_admin(api, accounts)
    host_player(api, "Ann")
    assert act(api, "Ann", "host").status_code == 204
    assert roles(api)["Ann"] == "host"
    ann = player_id(api, "Ann")
    assert api.delete(f"{ADMIN}/{ann}/host").status_code == 204
    assert roles(api)["Ann"] == "player"
    assert api.delete(f"{ADMIN}/{ann}/host").status_code == 404
    assert logged(api) == [("Root", "grant host", "Ann"), ("Root", "revoke host", "Ann")]


def test_a_host_needs_a_second_factor_and_an_approved_account(
    api: TestClient, accounts: OnAccounts, monkeypatch: pytest.MonkeyPatch
) -> None:
    signed_in_admin(api, accounts)
    other_browser(api, "Bob")
    monkeypatch.setenv("SIGN_UP", "approval")
    host_player(api, "Ann")
    for name, reason in (("Bob", "authenticator app or a passkey"), ("Ann", "Approve the account first")):
        refused = act(api, name, "host")
        assert refused.status_code == 409
        assert reason in refused.json()["detail"]


def test_an_administrator_stays_a_host_until_the_role_is_removed(api: TestClient, accounts: OnAccounts) -> None:
    signed_in_admin(api, accounts)
    root = player_id(api, "Root")
    assert api.delete(f"{ADMIN}/{root}/host").status_code == 409
    refused = api.delete(f"{ADMIN}/{root}/admin")
    assert (refused.status_code, refused.json()["detail"]) == (409, LAST_ADMIN)

    host_player(api, "Ann")
    accounts(lambda a: a.promote_admin("Ann"))
    assert api.delete(f"{ADMIN}/{player_id(api, 'Ann')}/admin").status_code == 204
    assert roles(api)["Ann"] == "host"
    assert api.delete(f"{ADMIN}/{player_id(api, 'Ann')}/admin").status_code == 404
    assert logged(api)[-1] == ("Root", "demote admin", "Ann")


def test_removing_the_second_factor_signs_the_player_out(api: TestClient, accounts: OnAccounts) -> None:
    signed_in_admin(api, accounts)
    token = host_player(api, "Ann")
    act(api, "Ann", "host")
    assert api.delete(f"{ADMIN}/{player_id(api, 'Ann')}/second-factor").status_code == 204
    assert players(api)["Ann"]["second_factor"] is False
    assert me(api, token) == 401
    assert logged(api)[-1] == ("Root", "remove second factor", "Ann")
    refused = api.delete(f"{ADMIN}/{player_id(api, 'Root')}/second-factor")
    assert (refused.status_code, refused.json()["detail"]) == (409, LAST_ADMIN)


def test_deleting_is_logged_by_name(api: TestClient, accounts: OnAccounts) -> None:
    signed_in_admin(api, accounts)
    other_browser(api, "Ann")
    assert api.delete(f"{ADMIN}/{player_id(api, 'Ann')}").status_code == 204
    assert "Ann" not in players(api)
    assert logged(api) == [("Root", "delete account", "Ann")]


# a reset password (a forced change at the next sign-in) ------------------------------------------------------------

CHOOSE = "Choose a new password first, on the Account page."
CHANGE = "/api/v1/me/password"


def reset(api: TestClient, name: str) -> str:
    answer = api.post(f"{ADMIN}/{player_id(api, name)}/password")
    assert answer.status_code == 200, answer.text
    temporary = answer.json()["password"]
    assert isinstance(temporary, str)
    assert len(temporary) >= 12
    return temporary


def test_a_reset_password_signs_the_player_out_and_must_be_changed(api: TestClient, accounts: OnAccounts) -> None:
    signed_in_admin(api, accounts)
    token = other_browser(api, "Ann")
    temporary = reset(api, "Ann")
    assert me(api, token) == 401
    assert logged(api) == [("Root", "reset password", "Ann")], "never the password itself"

    assert password_sign_in(api, "Ann").status_code == 401
    signed_in = api.post("/api/v1/sessions", json={"name": "Ann", "password": temporary})
    assert signed_in.json()["must_change_password"] is True
    refused = api.get("/api/v1/me/performances")
    assert (refused.status_code, refused.json()["detail"]) == (403, CHOOSE)

    chosen = secrets.token_urlsafe(16)
    assert api.post(CHANGE, json={"current_password": temporary, "password": chosen}).status_code == 204
    assert api.get("/api/v1/me").json()["must_change_password"] is False
    assert api.get("/api/v1/me/performances").status_code == 200
    api.cookies.clear()
    assert api.post("/api/v1/sessions", json={"name": "Ann", "password": chosen}).status_code == 200


def test_changing_the_password_needs_the_current_one_and_a_new_long_one(api: TestClient) -> None:
    register(api, "Ann")
    wrong = api.post(CHANGE, json={"current_password": "not it at all", "password": secrets.token_urlsafe(16)})
    assert (wrong.status_code, wrong.json()["detail"]) == (403, "Wrong password")
    for new in ("short", PASSWORD):
        refused = api.post(CHANGE, json={"current_password": PASSWORD, "password": new})
        assert refused.status_code == 422, new
    assert api.post("/api/v1/sessions", json={"name": "Ann", "password": PASSWORD}).status_code == 200


def test_changing_the_password_ends_every_other_session(api: TestClient) -> None:
    register(api, "Ann")
    elsewhere = api.cookies.get("karaoke_session")
    api.cookies.clear()
    api.post("/api/v1/sessions", json={"name": "Ann", "password": PASSWORD})
    assert api.post(CHANGE, json={"current_password": PASSWORD, "password": secrets.token_urlsafe(16)}).status_code == 204
    assert api.get("/api/v1/me").status_code == 200
    api.cookies.clear()
    assert api.get("/api/v1/me", headers={"Cookie": f"karaoke_session={elsewhere}"}).status_code == 401


def test_a_host_with_a_reset_password_has_no_host_powers_until_it_is_changed(api: TestClient, accounts: OnAccounts) -> None:
    signed_in_admin(api, accounts)
    host_player(api, "Ann")
    act(api, "Ann", "host")
    ann = player_id(api, "Ann")
    temporary = reset(api, "Ann")
    api.cookies.clear()
    api.post("/api/v1/sessions", json={"name": "Ann", "password": temporary})
    token = api.cookies.get("karaoke_session")
    found = accounts(lambda a: a.start_session(ann, second_factor=True))
    assert token is not None
    assert isinstance(found, str)
    assert accounts(lambda a: a.host_for(found)) is None


def test_an_administrator_changes_their_own_password_on_the_account_page(api: TestClient, accounts: OnAccounts) -> None:
    signed_in_admin(api, accounts)
    refused = api.post(f"{ADMIN}/{player_id(api, 'Root')}/password")
    assert refused.status_code == 409
    assert "Account page" in refused.json()["detail"]


def test_who_am_i_says_when_this_session_is_an_administrators(api: TestClient, accounts: OnAccounts) -> None:
    signed_in_admin(api, accounts)
    root = api.get("/api/v1/me").json()
    assert root["admin"] is True
    password_only = accounts(lambda a: a.start_session(root["player_id"]))
    assert isinstance(password_only, str)
    api.cookies.clear()
    api.cookies.set("karaoke_session", password_only)
    assert api.get("/api/v1/me").json()["admin"] is False, "no second factor, no powers"


def test_an_administrator_may_delete_their_own_account_while_there_is_another(api: TestClient, accounts: OnAccounts) -> None:
    signed_in_admin(api, accounts)
    root = player_id(api, "Root")
    host_player(api, "Ann")
    accounts(lambda a: a.promote_admin("Ann"))
    assert api.delete(f"{ADMIN}/{root}").status_code == 204
    assert api.get(ADMIN).status_code == 401
    deleted = accounts(lambda a: a.find(root))
    assert deleted is None

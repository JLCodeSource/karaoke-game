"""Making the first host from the command line: ``python -m host_cli`` (docs/security/hosts.md). Real Postgres."""

import asyncio
import secrets
from collections.abc import Awaitable, Callable

import pyotp
import pytest
from sqlalchemy import text

import host_cli
from db import make_engine, make_sessions
from host_audit import HostAudit, LoggedAction
from players import Accounts

PASSWORD = secrets.token_urlsafe(16)

type OnDb = Callable[[Callable[[Accounts, HostAudit], Awaitable[object]]], object]


@pytest.fixture
def on_db(database_url: str, monkeypatch: pytest.MonkeyPatch) -> OnDb:
    """Run work on Accounts and the audit log with an engine of its own; the tables start empty."""

    def run(work: Callable[[Accounts, HostAudit], Awaitable[object]]) -> object:
        async def go() -> object:
            engine = make_engine(database_url)
            try:
                sessions = make_sessions(engine)
                return await work(Accounts(sessions), HostAudit(sessions))
            finally:
                await engine.dispose()

        return asyncio.run(go())

    async def wipe(_accounts: Accounts, _audit: HostAudit) -> None:
        engine = make_engine(database_url)
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE players, host_actions CASCADE"))
        await engine.dispose()

    run(wipe)
    monkeypatch.setenv("DATABASE_URL", database_url)
    return run


def add_player(on_db: OnDb, name: str, *, app: bool) -> None:
    async def work(accounts: Accounts, _audit: HostAudit) -> None:
        player = await accounts.register(name, PASSWORD)
        if app:
            secret, _ = await accounts.start_totp(player.player_id, name)
            assert await accounts.confirm_totp(player.player_id, pyotp.TOTP(secret).now())

    on_db(work)


def host_names(on_db: OnDb) -> list[str]:
    async def work(accounts: Accounts, _audit: HostAudit) -> list[str]:
        return [host.name for host in await accounts.hosts()]

    names = on_db(work)
    assert isinstance(names, list)
    return names


def logged(on_db: OnDb) -> list[tuple[str, str, str | None]]:
    async def work(_accounts: Accounts, audit: HostAudit) -> list[LoggedAction]:
        return await audit.recent()

    actions = on_db(work)
    assert isinstance(actions, list)
    return [(a.actor, a.action, a.target) for a in actions]


def test_grant_makes_a_host_and_logs_it(on_db: OnDb, capsys: pytest.CaptureFixture[str]) -> None:
    add_player(on_db, "Ann", app=True)
    assert host_cli.main(["grant", "ann"]) == 0
    assert host_names(on_db) == ["Ann"]
    assert "Ann is now a host" in capsys.readouterr().out
    assert logged(on_db) == [("command line", "grant host", "Ann")]


def test_grant_refuses_a_player_without_a_second_factor(on_db: OnDb, capsys: pytest.CaptureFixture[str]) -> None:
    add_player(on_db, "Bob", app=False)
    assert host_cli.main(["grant", "Bob"]) == 1
    assert "authenticator app or a passkey" in capsys.readouterr().err
    assert host_names(on_db) == []


@pytest.mark.usefixtures("on_db")
def test_grant_refuses_an_unknown_name(capsys: pytest.CaptureFixture[str]) -> None:
    assert host_cli.main(["grant", "Nobody"]) == 1
    assert "No player is called Nobody" in capsys.readouterr().err


def test_list_and_revoke(on_db: OnDb, capsys: pytest.CaptureFixture[str]) -> None:
    add_player(on_db, "Ann", app=True)
    host_cli.main(["grant", "Ann"])
    capsys.readouterr()
    assert host_cli.main(["list"]) == 0
    assert capsys.readouterr().out.split() == ["Ann"]
    assert host_cli.main(["revoke", "ANN"]) == 0
    assert host_names(on_db) == []
    assert host_cli.main(["revoke", "Ann"]) == 1, "not a host any more"
    assert logged(on_db)[0] == ("command line", "revoke host", "Ann"), "newest first"


def test_without_a_database_it_says_so(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert host_cli.main(["list"]) == 2
    assert "DATABASE_URL" in capsys.readouterr().err


def admin_names(on_db: OnDb) -> list[str]:
    async def work(accounts: Accounts, _audit: HostAudit) -> list[str]:
        return [host.name for host in await accounts.hosts() if await accounts.is_admin(host.player_id)]

    found = on_db(work)
    assert isinstance(found, list)
    return found


def logged_actions(on_db: OnDb) -> list[tuple[str, str, str | None]]:
    async def work(_accounts: Accounts, audit: HostAudit) -> list[tuple[str, str, str | None]]:
        return [(a.actor, a.action, a.target) for a in reversed(await audit.recent())]

    found = on_db(work)
    assert isinstance(found, list)
    return found


def test_promote_admin_and_demote_admin_are_logged_as_the_command_line(
    on_db: OnDb, capsys: pytest.CaptureFixture[str]
) -> None:
    add_player(on_db, "Ann", app=True)
    assert host_cli.main(["promote-admin", "ann"]) == 0
    assert admin_names(on_db) == ["Ann"]
    assert host_cli.main(["demote-admin", "ann"]) == 0
    assert admin_names(on_db) == []
    assert host_names(on_db) == ["Ann"], "still a host"
    assert logged_actions(on_db) == [("command line", "promote admin", "Ann"), ("command line", "demote admin", "Ann")]
    assert capsys.readouterr().out == "Ann is now an administrator\nAnn is no longer an administrator\n"


@pytest.mark.parametrize(
    ("command", "message"),
    [
        (["promote-admin", "Nobody"], "No player is called Nobody"),
        (["promote-admin", "Bob"], "Bob needs an authenticator app or a passkey on their account first"),
        (["demote-admin", "Bob"], "Bob is not an administrator"),
        (["revoke", "Ann"], "Ann is an administrator, who is always a host"),
    ],
)
def test_admin_refusals(on_db: OnDb, capsys: pytest.CaptureFixture[str], command: list[str], message: str) -> None:
    add_player(on_db, "Ann", app=True)
    add_player(on_db, "Bob", app=False)
    assert host_cli.main(["promote-admin", "Ann"]) == 0
    capsys.readouterr()
    assert host_cli.main(command) == 1
    assert capsys.readouterr().err.strip() == message

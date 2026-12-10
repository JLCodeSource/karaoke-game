"""Manage hosts and administrators from the command line, on the server itself (docs/security/hosts.md).

    docker compose exec karaoke-app /app/.venv/bin/python -m host_cli grant <name>
    docker compose exec karaoke-app /app/.venv/bin/python -m host_cli revoke <name>
    docker compose exec karaoke-app /app/.venv/bin/python -m host_cli list
    docker compose exec karaoke-app /app/.venv/bin/python -m host_cli promote-admin <name>
    docker compose exec karaoke-app /app/.venv/bin/python -m host_cli demote-admin <name>

This is how the owner makes the first host or administrator without the API key. The player needs an account with an
authenticator app or a passkey first. promote-admin makes an administrator, who is a host too. Role changes go into
the audit log as "command line". Exit status: 0 done, 1 refused, 2 no database.
"""

import argparse
import asyncio
import sys
from collections.abc import Awaitable

from db import make_engine, make_sessions
from host_audit import Actor, HostAudit, grant_host, log_host_action, revoke_host
from players import (
    Accounts,
    AdminIsHostError,
    NotApprovedError,
    PlayerInfo,
    SecondFactorNeededError,
    UnknownPlayerError,
    name_key,
)
from settings import get_settings

COMMAND_LINE = Actor("command line")


def _refuse(message: str) -> int:
    print(message, file=sys.stderr)
    return 1


async def _give_role(name: str, change: Awaitable[PlayerInfo], role: str) -> int:
    """Wait for the change that gives the named player a role, and say how it went."""
    try:
        player = await change
    except UnknownPlayerError:
        return _refuse(f"No player is called {name}")
    except NotApprovedError:
        return _refuse(f"{name} is waiting for approval")
    except SecondFactorNeededError:
        return _refuse(f"{name} needs an authenticator app or a passkey on their account first")
    print(f"{player.name} is now {role}")
    return 0


async def _grant(accounts: Accounts, audit: HostAudit, name: str) -> int:
    return await _give_role(name, grant_host(accounts, audit, COMMAND_LINE, name), "a host")


async def _revoke(accounts: Accounts, audit: HostAudit, name: str) -> int:
    host = next((h for h in await accounts.hosts() if name_key(h.name) == name_key(name)), None)
    try:
        if host is None or await revoke_host(accounts, audit, COMMAND_LINE, host.player_id) is None:
            return _refuse(f"{name} is not a host")
    except AdminIsHostError:
        return _refuse(f"{name} is an administrator, who is always a host")
    print(f"{host.name} is no longer a host")
    return 0


async def _promote(accounts: Accounts, audit: HostAudit, name: str) -> int:
    async def promote() -> PlayerInfo:
        admin = await accounts.promote_admin(name)
        await log_host_action(audit, COMMAND_LINE, "promote admin", admin.name)
        return admin

    return await _give_role(name, promote(), "an administrator")


async def _demote(accounts: Accounts, audit: HostAudit, name: str) -> int:
    admin = await accounts.demote_admin(name)
    if admin is None:
        return _refuse(f"{name} is not an administrator")
    await log_host_action(audit, COMMAND_LINE, "demote admin", admin.name)
    print(f"{admin.name} is no longer an administrator")
    return 0


async def _list(accounts: Accounts) -> int:
    for host in await accounts.hosts():
        print(host.name)
    return 0


async def _run(url: str, args: argparse.Namespace) -> int:
    engine = make_engine(url)
    try:
        sessions = make_sessions(engine)
        accounts, audit = Accounts(sessions), HostAudit(sessions)
        if args.command == "grant":
            return await _grant(accounts, audit, args.name)
        if args.command == "revoke":
            return await _revoke(accounts, audit, args.name)
        if args.command == "promote-admin":
            return await _promote(accounts, audit, args.name)
        if args.command == "demote-admin":
            return await _demote(accounts, audit, args.name)
        return await _list(accounts)
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m host_cli", description="Grant, revoke or list hosts; promote or demote admins."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("grant", help="make a player a host").add_argument("name")
    commands.add_parser("revoke", help="end a player's host role").add_argument("name")
    commands.add_parser("list", help="list the hosts")
    commands.add_parser("promote-admin", help="make a player an administrator").add_argument("name")
    commands.add_parser("demote-admin", help="end a player's administrator role").add_argument("name")
    args = parser.parse_args(argv)
    url = get_settings().database_url
    if not url:
        print("DATABASE_URL is not set: hosts live in the catalog database", file=sys.stderr)
        return 2
    return asyncio.run(_run(url, args))


if __name__ == "__main__":
    sys.exit(main())

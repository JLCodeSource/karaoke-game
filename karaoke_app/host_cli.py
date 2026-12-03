"""Manage hosts from the command line, on the server itself (docs/security/hosts.md).

    docker compose exec karaoke-app python -m host_cli grant <name>
    docker compose exec karaoke-app python -m host_cli revoke <name>
    docker compose exec karaoke-app python -m host_cli list

This is how the owner makes the first host without the API key. The player needs an account with an authenticator app
or a passkey first. Grants and revokes go into the audit log as "command line". Exit status: 0 done, 1 refused,
2 no database.
"""

import argparse
import asyncio
import sys

from db import make_engine, make_sessions
from host_audit import Actor, HostAudit
from players import Accounts, SecondFactorNeededError, UnknownPlayerError, name_key
from settings import get_settings

COMMAND_LINE = Actor("command line")


def _refuse(message: str) -> int:
    print(message, file=sys.stderr)
    return 1


async def _grant(accounts: Accounts, audit: HostAudit, name: str) -> int:
    try:
        host = await accounts.make_host(name)
    except UnknownPlayerError:
        return _refuse(f"No player is called {name}")
    except SecondFactorNeededError:
        return _refuse(f"{name} needs an authenticator app or a passkey on their account first")
    await audit.record(COMMAND_LINE, "grant host", host.name)
    print(f"{host.name} is now a host")
    return 0


async def _revoke(accounts: Accounts, audit: HostAudit, name: str) -> int:
    host = next((h for h in await accounts.hosts() if name_key(h.name) == name_key(name)), None)
    if host is None or await accounts.revoke_host(host.player_id) is None:
        return _refuse(f"{name} is not a host")
    await audit.record(COMMAND_LINE, "revoke host", host.name)
    print(f"{host.name} is no longer a host")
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
        return await _list(accounts)
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m host_cli", description="Grant, revoke or list hosts.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("grant", help="make a player a host").add_argument("name")
    commands.add_parser("revoke", help="end a player's host role").add_argument("name")
    commands.add_parser("list", help="list the hosts")
    args = parser.parse_args(argv)
    url = get_settings().database_url
    if not url:
        print("DATABASE_URL is not set: hosts live in the catalog database", file=sys.stderr)
        return 2
    return asyncio.run(_run(url, args))


if __name__ == "__main__":
    sys.exit(main())

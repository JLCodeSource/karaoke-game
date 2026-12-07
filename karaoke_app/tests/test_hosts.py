"""The host role on player accounts (karaoke-players-host-role; docs/security/hosts.md). Real Postgres."""

import secrets
import time
from collections.abc import AsyncIterator

import pyotp
import pytest
import pytest_asyncio
from sqlalchemy import text

from db import make_engine, make_sessions
from players import Accounts, PlayerInfo, SecondFactorNeededError, UnknownPlayerError

PASSWORD = secrets.token_urlsafe(16)
pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def accounts(database_url: str) -> AsyncIterator[Accounts]:
    engine = make_engine(database_url)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE players CASCADE"))
    yield Accounts(make_sessions(engine))
    await engine.dispose()


async def with_authenticator(accounts: Accounts, name: str) -> PlayerInfo:
    """A new player whose authenticator app is on."""
    player = await accounts.register(name, PASSWORD)
    secret, _ = await accounts.start_totp(player.player_id, name)
    assert await accounts.confirm_totp(player.player_id, pyotp.TOTP(secret).now())
    return player


async def test_a_new_player_is_not_a_host(accounts: Accounts) -> None:
    player = await accounts.register("Ann", PASSWORD)
    assert not await accounts.is_host(player.player_id)
    assert await accounts.hosts() == []


async def test_a_player_without_a_second_factor_cannot_be_made_a_host(accounts: Accounts) -> None:
    player = await accounts.register("Ann", PASSWORD)
    with pytest.raises(SecondFactorNeededError):
        await accounts.make_host("ann")
    assert not await accounts.is_host(player.player_id)


async def test_a_player_with_an_authenticator_app_can_be_made_a_host(accounts: Accounts) -> None:
    player = await with_authenticator(accounts, "Ann")
    assert await accounts.make_host("ann") == player  # the name is matched ignoring case
    assert await accounts.is_host(player.player_id)
    assert await accounts.hosts() == [player]


async def test_a_player_with_a_passkey_can_be_made_a_host(accounts: Accounts) -> None:
    player = await accounts.register("Bob", PASSWORD)
    await accounts.add_passkey(player.player_id, "credential-1", "public-key", 0)
    assert await accounts.make_host("Bob") == player
    assert await accounts.is_host(player.player_id)


async def test_an_unknown_name_cannot_be_made_a_host(accounts: Accounts) -> None:
    with pytest.raises(UnknownPlayerError):
        await accounts.make_host("Nobody")


async def test_a_host_can_be_revoked(accounts: Accounts) -> None:
    ann = await with_authenticator(accounts, "Ann")
    bob = await with_authenticator(accounts, "Bob")
    await accounts.make_host("Ann")
    await accounts.make_host("Bob")
    assert await accounts.revoke_host(ann.player_id)
    assert not await accounts.is_host(ann.player_id)
    assert await accounts.hosts() == [bob]
    assert not await accounts.revoke_host(ann.player_id), "not a host any more"


async def test_a_host_session_counts_only_when_signed_in_with_a_second_factor(accounts: Accounts) -> None:
    ann = await with_authenticator(accounts, "Ann")
    await accounts.make_host("Ann")
    password_only = await accounts.start_session(ann.player_id)
    with_second_factor = await accounts.start_session(ann.player_id, second_factor=True)
    assert await accounts.host_for(password_only) is None
    assert await accounts.host_for(with_second_factor) == ann
    assert await accounts.player_for(password_only) == ann, "still an ordinary player's session"


async def test_a_player_who_is_not_a_host_has_no_host_session(accounts: Accounts) -> None:
    bob = await with_authenticator(accounts, "Bob")
    assert await accounts.host_for(await accounts.start_session(bob.player_id, second_factor=True)) is None
    assert await accounts.host_for(None) is None
    assert await accounts.host_for("made-up") is None


async def test_an_expired_host_session_is_nobody(accounts: Accounts) -> None:
    ann = await with_authenticator(accounts, "Ann")
    await accounts.make_host("Ann")
    assert await accounts.host_for(await accounts.start_session(ann.player_id, days=0, second_factor=True)) is None


async def test_a_host_who_drops_their_last_second_factor_loses_host_powers(accounts: Accounts) -> None:
    ann = await accounts.register("Ann", PASSWORD)
    secret, _ = await accounts.start_totp(ann.player_id, "Ann")
    now = time.time()
    accounts.clock = lambda: now
    assert await accounts.confirm_totp(ann.player_id, pyotp.TOTP(secret).at(now))
    await accounts.make_host("Ann")
    token = await accounts.start_session(ann.player_id, second_factor=True)
    assert await accounts.host_for(token) == ann
    accounts.clock = lambda: now + 30
    assert await accounts.remove_totp(ann.player_id, pyotp.TOTP(secret).at(now + 30))
    assert await accounts.host_for(token) is None

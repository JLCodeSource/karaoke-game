"""The administrator role, above hosts (karaoke-admin-role; docs/security/hosts.md). Real Postgres."""

import secrets
from collections.abc import AsyncIterator

import pyotp
import pytest
import pytest_asyncio
from sqlalchemy import text

from db import make_engine, make_sessions
from players import (
    Accounts,
    AdminIsHostError,
    NotApprovedError,
    PlayerInfo,
    SecondFactorNeededError,
    UnknownPlayerError,
)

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
    player = await accounts.register(name, PASSWORD)
    secret, _ = await accounts.start_totp(player.player_id, name)
    assert await accounts.confirm_totp(player.player_id, pyotp.TOTP(secret).now())
    return player


async def test_promoting_makes_an_administrator_who_is_also_a_host(accounts: Accounts) -> None:
    ann = await with_authenticator(accounts, "Ann")
    assert await accounts.promote_admin("ann") == ann
    assert await accounts.is_admin(ann.player_id)
    assert await accounts.hosts() == [ann]
    session = await accounts.start_session(ann.player_id, second_factor=True)
    assert await accounts.admin_for(session) == ann


async def test_an_administrator_needs_a_second_factor(accounts: Accounts) -> None:
    ann = await accounts.register("Ann", PASSWORD)
    with pytest.raises(SecondFactorNeededError):
        await accounts.promote_admin("Ann")
    assert not await accounts.is_admin(ann.player_id)


async def test_a_password_only_session_has_no_admin_powers(accounts: Accounts) -> None:
    ann = await with_authenticator(accounts, "Ann")
    await accounts.promote_admin("Ann")
    assert await accounts.admin_for(await accounts.start_session(ann.player_id)) is None
    assert await accounts.admin_for(None) is None


async def test_a_host_is_not_an_administrator(accounts: Accounts) -> None:
    bob = await with_authenticator(accounts, "Bob")
    await accounts.make_host("Bob")
    assert await accounts.admin_for(await accounts.start_session(bob.player_id, second_factor=True)) is None


async def test_an_unknown_name_cannot_be_promoted(accounts: Accounts) -> None:
    with pytest.raises(UnknownPlayerError):
        await accounts.promote_admin("Nobody")


async def test_demoting_leaves_the_player_a_host(accounts: Accounts) -> None:
    ann = await with_authenticator(accounts, "Ann")
    await accounts.promote_admin("Ann")
    assert await accounts.demote_admin("ANN") == ann
    assert not await accounts.is_admin(ann.player_id)
    assert await accounts.is_host(ann.player_id)
    assert await accounts.demote_admin("Ann") is None, "not an administrator any more"
    assert await accounts.demote_admin("Nobody") is None


async def test_an_administrators_host_role_cannot_be_revoked(accounts: Accounts) -> None:
    ann = await with_authenticator(accounts, "Ann")
    await accounts.promote_admin("Ann")
    with pytest.raises(AdminIsHostError):
        await accounts.revoke_host(ann.player_id)
    assert await accounts.is_host(ann.player_id)


async def test_a_pending_account_waits_until_it_is_approved(accounts: Accounts) -> None:
    ann = await accounts.register("Ann", PASSWORD, pending=True)
    session = await accounts.start_session(ann.player_id)
    waiting = await accounts.player_for(session)
    assert waiting is not None
    assert waiting.pending
    assert await accounts.approve(ann.player_id) == ann
    approved = await accounts.player_for(session)
    assert approved is not None
    assert not approved.pending
    assert await accounts.approve(ann.player_id) is None, "nothing left to approve"


async def test_an_account_is_approved_unless_asked_otherwise(accounts: Accounts) -> None:
    ann = await accounts.register("Ann", PASSWORD)
    assert not ann.pending
    assert await accounts.approve(ann.player_id) is None


async def test_a_pending_player_cannot_be_made_a_host(accounts: Accounts) -> None:
    player = await accounts.register("Ann", PASSWORD, pending=True)
    await accounts.add_passkey(player.player_id, "credential-1", "public-key", 0)
    with pytest.raises(NotApprovedError):
        await accounts.make_host("Ann")
    assert not await accounts.is_host(player.player_id)


async def test_promoting_a_pending_account_approves_it(accounts: Accounts) -> None:
    ann = await accounts.register("Ann", PASSWORD, pending=True)
    await accounts.add_passkey(ann.player_id, "credential-1", "public-key", 0)
    await accounts.promote_admin("Ann")
    session = await accounts.start_session(ann.player_id, second_factor=True)
    found = await accounts.admin_for(session)
    assert found is not None
    assert not found.pending

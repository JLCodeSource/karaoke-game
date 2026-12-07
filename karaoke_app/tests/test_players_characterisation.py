"""Characterisation: Accounts' edge cases (rehash, TOTP replacement, passkey lookups) on a real Postgres."""

import json
import secrets
import time
import uuid
from collections.abc import AsyncIterator

import pyotp
import pytest
import pytest_asyncio
from argon2 import PasswordHasher
from sqlalchemy import select, text

from db import make_engine, make_sessions
from players import Accounts, Credential

pytestmark = pytest.mark.asyncio

PASSWORD = secrets.token_urlsafe(16)  # a fresh one each run: nothing secret in the source


@pytest_asyncio.fixture
async def accounts(database_url: str) -> AsyncIterator[Accounts]:
    engine = make_engine(database_url)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE players CASCADE"))
    yield Accounts(make_sessions(engine))
    await engine.dispose()


async def test_the_timing_equaliser_password_never_signs_in_an_unknown_name(accounts: Accounts) -> None:
    dummy = "not a real password: equalises timing for unknown names"
    assert await accounts.check_password("nobody", dummy) is None


async def test_an_old_hash_is_upgraded_on_the_next_sign_in(accounts: Accounts) -> None:
    player = await accounts.register("Ann", PASSWORD)
    weak = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1).hash(PASSWORD)
    async with accounts.sessions() as session, session.begin():
        row = (await session.execute(select(Credential).where(Credential.kind == "password"))).scalar_one()
        row.secret = weak
    assert await accounts.check_password("Ann", PASSWORD) == player
    async with accounts.sessions() as session:
        stored = (await session.execute(select(Credential.secret).where(Credential.kind == "password"))).scalar_one()
    assert stored != weak
    assert PasswordHasher().check_needs_rehash(stored) is False


async def test_ending_a_session_without_a_token_does_nothing(accounts: Accounts) -> None:
    await accounts.end_session(None)
    await accounts.end_session("")


async def test_starting_totp_again_replaces_the_unconfirmed_secret(accounts: Accounts) -> None:
    player = await accounts.register("Ann", PASSWORD)
    first, _ = await accounts.start_totp(player.player_id, "Ann")
    second, _ = await accounts.start_totp(player.player_id, "Ann")
    assert first != second
    assert await accounts.totp_state(player.player_id) == "pending"
    assert not await accounts.confirm_totp(player.player_id, pyotp.TOTP(first).now())
    assert await accounts.confirm_totp(player.player_id, pyotp.TOTP(second).now())


async def test_confirming_without_a_pending_secret_or_with_a_wrong_code_fails(accounts: Accounts) -> None:
    player = await accounts.register("Ann", PASSWORD)
    assert not await accounts.confirm_totp(player.player_id, "123456")
    await accounts.start_totp(player.player_id, "Ann")
    assert not await accounts.confirm_totp(player.player_id, "not digits")
    assert await accounts.totp_state(player.player_id) == "pending"


async def test_setting_up_totp_again_replaces_the_one_that_is_on(accounts: Accounts) -> None:
    player = await accounts.register("Ann", PASSWORD)
    now = time.time()
    accounts.clock = lambda: now
    old, _ = await accounts.start_totp(player.player_id, "Ann")
    assert await accounts.confirm_totp(player.player_id, pyotp.TOTP(old).at(now))
    new, _ = await accounts.start_totp(player.player_id, "Ann")
    later = now + 60
    accounts.clock = lambda: later
    assert await accounts.confirm_totp(player.player_id, pyotp.TOTP(new).at(later))
    accounts.clock = lambda: later + 60
    assert not await accounts.check_totp(player.player_id, pyotp.TOTP(old).at(later + 60))
    assert await accounts.check_totp(player.player_id, pyotp.TOTP(new).at(later + 60))


async def test_a_wrong_or_missing_code_is_refused_and_a_used_code_is_not_accepted_twice(accounts: Accounts) -> None:
    player = await accounts.register("Ann", PASSWORD)
    now = time.time()
    accounts.clock = lambda: now
    secret, _ = await accounts.start_totp(player.player_id, "Ann")
    assert not await accounts.check_totp(player.player_id, pyotp.TOTP(secret).at(now)), "not on yet"
    assert await accounts.confirm_totp(player.player_id, pyotp.TOTP(secret).at(now))
    assert not await accounts.check_totp(player.player_id, None)
    nearby = {pyotp.TOTP(secret).at(now + drift) for drift in (-30, 0, 30)}
    wrong = next(code for code in ("000000", "111111") if code not in nearby)
    assert not await accounts.check_totp(player.player_id, wrong)
    reused = pyotp.TOTP(secret).at(now)
    assert not await accounts.check_totp(player.player_id, reused), "used for the confirmation"
    assert not await accounts.remove_totp(player.player_id, "nonsense")
    assert await accounts.totp_state(player.player_id) == "on"


async def test_a_passkey_lookup_skips_rows_that_only_mention_the_id(accounts: Accounts) -> None:
    player = await accounts.register("Ann", PASSWORD)
    await accounts.add_passkey(player.player_id, "real-id", "decoy-id", 0)  # another field holds the searched text
    assert await accounts.find_passkey("decoy-id") is None
    found = await accounts.find_passkey("real-id")
    assert found is not None
    assert found[0] == player
    assert found[1]["sign_count"] == 0


async def test_updating_a_sign_count_for_an_unknown_row_changes_nothing(accounts: Accounts) -> None:
    player = await accounts.register("Ann", PASSWORD)
    row = await accounts.add_passkey(player.player_id, "id-1", "key-1", 3)
    await accounts.update_sign_count(str(uuid.uuid4()), 9)
    await accounts.update_sign_count(row, 7)
    found = await accounts.find_passkey("id-1")
    assert found is not None
    assert json.loads(json.dumps(found[1]))["sign_count"] == 7


async def test_removing_a_passkey_needs_the_right_owner_and_kind(accounts: Accounts) -> None:
    ann = await accounts.register("Ann", PASSWORD)
    bob = await accounts.register("Bob", PASSWORD)
    row = await accounts.add_passkey(ann.player_id, "id-1", "key-1", 0)
    assert not await accounts.remove_passkey(bob.player_id, row), "someone else's"
    assert not await accounts.remove_passkey(ann.player_id, str(uuid.uuid4())), "no such row"
    async with accounts.sessions() as session:
        password_row = (
            await session.execute(
                select(Credential.credential_id).where(
                    Credential.kind == "password", Credential.player_id == uuid.UUID(ann.player_id)
                )
            )
        ).scalar_one()
    assert not await accounts.remove_passkey(ann.player_id, str(password_row)), "not a passkey"
    assert await accounts.remove_passkey(ann.player_id, row)

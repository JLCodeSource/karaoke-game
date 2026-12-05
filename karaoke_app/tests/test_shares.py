"""Share links: an unguessable token, kept only as its hash, revocable, with an optional expiry (karaoke-video-share-link)."""

import hashlib
import re

import pytest
from fakes import FakeClock, FakeStorage

from shares import ShareStore
from store import list_names

REC = "0123456789abcdef0123456789abcdef"


@pytest.fixture
def storage() -> FakeStorage:
    return FakeStorage()


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(1_000_000.0)


@pytest.fixture
def shares(storage: FakeStorage, clock: FakeClock) -> ShareStore:
    return ShareStore(storage, "recordings", clock=clock)


@pytest.mark.asyncio
async def test_a_token_is_at_least_128_random_bits_and_never_repeats(shares: ShareStore) -> None:
    tokens = [(await shares.create("ann", REC))[1] for _ in range(50)]
    for token in tokens:
        assert re.fullmatch(r"[A-Za-z0-9_-]{43}", token), "256 bits from secrets.token_urlsafe(32)"
    assert len(set(tokens)) == len(tokens)


@pytest.mark.asyncio
async def test_only_the_tokens_hash_is_stored(shares: ShareStore, storage: FakeStorage) -> None:
    share, token = await shares.create("ann", REC)
    names = [n for n in await list_names(storage, "recordings") if n]
    assert names == [f"share.{hashlib.sha256(token.encode()).hexdigest()}.json"]
    stored = await storage.get_object("recordings", names[0])
    assert token.encode() not in stored
    assert share.share_id.encode() in stored
    assert (share.player_id, share.recording_id, share.expires_at) == ("ann", REC, None)


@pytest.mark.asyncio
async def test_the_token_finds_its_share_and_nothing_else_does(shares: ShareStore) -> None:
    share, token = await shares.create("ann", REC)
    assert await shares.find(token) == share
    assert await shares.find(token[:-1] + ("A" if token[-1] != "A" else "B")) is None
    for odd in ["", "../share", "x" * 43 + "/", "a" * 200]:
        assert await shares.find(odd) is None


@pytest.mark.asyncio
async def test_an_expiring_share_stops_working_when_it_expires(shares: ShareStore, clock: FakeClock) -> None:
    share, token = await shares.create("ann", REC, expires_in=3600)
    assert share.expires_at == clock.now + 3600
    clock.now += 3599
    assert await shares.find(token) == share
    clock.now += 1
    assert await shares.find(token) is None
    _, forever = await shares.create("ann", REC)
    clock.now += 10 * 365 * 86400
    assert await shares.find(forever) is not None


@pytest.mark.asyncio
async def test_only_the_owner_lists_and_revokes_a_share(shares: ShareStore) -> None:
    share, token = await shares.create("ann", REC)
    other, _ = await shares.create("ann", "f" * 32)
    assert await shares.list_for("bob") == []
    assert await shares.revoke("bob", share.share_id) is False
    assert await shares.find(token) == share
    assert [s.share_id for s in await shares.list_for("ann", REC)] == [share.share_id]
    assert {s.share_id for s in await shares.list_for("ann")} == {share.share_id, other.share_id}
    assert await shares.revoke("ann", share.share_id) is True
    assert await shares.find(token) is None
    assert await shares.revoke("ann", share.share_id) is False


@pytest.mark.asyncio
async def test_revoking_all_removes_a_players_shares_of_one_recording_or_of_every_one(
    shares: ShareStore, storage: FakeStorage
) -> None:
    other_rec = "f" * 32
    _, first = await shares.create("ann", REC)
    _, second = await shares.create("ann", REC, expires_in=60)
    _, elsewhere = await shares.create("ann", other_rec)
    _, bobs = await shares.create("bob", REC)
    assert await shares.revoke_all("ann", REC) == 2
    assert await shares.find(first) is None
    assert await shares.find(second) is None
    assert await shares.find(elsewhere) is not None, "a share of another recording stays"
    assert await shares.find(bobs) is not None, "another player's share of the same id stays"
    assert await shares.revoke_all("ann") == 1
    assert await shares.find(elsewhere) is None
    assert await shares.revoke_all("ann") == 0
    assert len([n for n in await list_names(storage, "recordings") if n]) == 1, "only bob's share object is left"

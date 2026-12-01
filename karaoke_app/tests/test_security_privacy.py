"""Whose recordings, pitch traces and scores are whose: ids are checked strictly, and a player reaches only their own data.

See docs/security/recordings-and-traces-privacy.md for every route and store method.
"""

import uuid

import pytest
from fakes import FakeStorage

from pitch_traces import PitchTraceStore
from recordings import RecordingStore

REAL_ID = uuid.uuid4().hex
PLAYER = str(uuid.uuid4())

# Ids that str.isalnum() accepts (or that look right) but that are not 32 lower-case ASCII hex digits.
BAD_IDS = [
    "0" * 31 + "²",  # superscript two: isalnum() is true
    "٣" * 32,  # Arabic-Indic digit three
    "0" * 31 + "\uff41",  # full-width letter a
    "A" * 32,  # upper case
    "g" * 32,  # not hex
    "0" * 31,  # one short
    "0" * 33,  # one long
    REAL_ID + "\n",  # a trailing newline
    "",
]


class SpyStorage(FakeStorage):
    """Remembers every call, so a test can see that a bad id never reached an object key."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[tuple[str, str]] = []

    async def object_exists(self, bucket_name: str, object_key: str) -> bool:
        self.calls.append(("exists", object_key))
        return await super().object_exists(bucket_name, object_key)

    async def get_object(self, bucket_name: str, object_key: str) -> bytes:
        self.calls.append(("get", object_key))
        return await super().get_object(bucket_name, object_key)

    async def delete_object(self, bucket_name: str, object_key: str) -> None:
        self.calls.append(("delete", object_key))
        await super().delete_object(bucket_name, object_key)


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", BAD_IDS, ids=repr)
async def test_a_trace_id_that_is_not_lower_case_hex_never_reaches_storage(bad: str) -> None:
    storage = SpyStorage()
    store = PitchTraceStore(storage, "traces")
    assert await store.get(bad) is None
    assert not await store.delete(bad)
    assert storage.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", BAD_IDS, ids=repr)
async def test_a_recording_id_that_is_not_lower_case_hex_never_reaches_storage(bad: str) -> None:
    storage = SpyStorage()
    store = RecordingStore(storage, "recs", max_bytes=1000)
    assert await store.get_info(PLAYER, bad) is None
    assert not await store.delete(PLAYER, bad)
    assert storage.calls == []

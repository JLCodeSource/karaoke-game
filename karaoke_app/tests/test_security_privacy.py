"""Whose recordings, pitch traces and scores are whose: ids are checked strictly, and a player reaches only their own data.

See docs/security/recordings-and-traces-privacy.md for every route and store method.
"""

import asyncio
import importlib
import json
import secrets
import uuid
from collections.abc import Iterator

import httpx
import pytest
from conftest import HOST_SESSION
from fakes import FakeStorage
from fastapi.testclient import TestClient
from sqlalchemy import text
from test_recordings import synthetic_take

from catalog import Catalog, SongDoc
from db import make_engine, make_sessions
from pitch_traces import PitchTraceStore
from recordings import RecordingStore
from settings import get_settings
from shared.testing.servers import MinioServer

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


# two singers on the real servers ----------------------------------------------------------------------------------

HOST = "game.test"
SONG = str(uuid.uuid4())
PASSWORD = secrets.token_urlsafe(16)
KEY = HOST_SESSION  # the traces of every singer are a host's to read and delete
TRACES = "/api/v1/debug/pitch-traces"
FIELDS = ["t", "source", "detector", "hz", "clarity", "rms", "voiced", "smoothed_hz", "shown_midi", "target_midi", "song_time"]


def synthetic_trace() -> dict[str, object]:
    row = [0.0, "phone", "mpm", 220.0, 0.9, 0.05, True, 220.0, 57.0, 57, 0.0]
    return {"version": 1, "started_at": "2026-11-25T10:00:00Z", "fields": FIELDS, "rows": [row]}


class Singers:
    """Ann, Bob and an anonymous visitor on one app (it has one event loop, so one client): each property loads that
    person's cookies into the client and returns it."""

    def __init__(self, client: TestClient) -> None:
        self._client = client
        self._jars: dict[str, dict[str, str]] = {"ann": {}, "bob": {}, "nobody": {}}
        self._active = "nobody"

    def _as(self, who: str) -> TestClient:
        self._jars[self._active] = dict(self._client.cookies.items())
        self._client.cookies.clear()
        for name, value in self._jars[who].items():
            self._client.cookies.set(name, value)
        self._active = who
        return self._client

    @property
    def ann(self) -> TestClient:
        return self._as("ann")

    @property
    def bob(self) -> TestClient:
        return self._as("bob")

    @property
    def nobody(self) -> TestClient:
        return self._as("nobody")


@pytest.fixture
def singers(database_url: str, minio_storage: object, monkeypatch: pytest.MonkeyPatch) -> Iterator[Singers]:
    del minio_storage  # MINIO_* point at the test server, with this test's own buckets
    monkeypatch.setenv("DATABASE_URL", database_url)

    async def wipe_and_seed() -> None:
        engine = make_engine(database_url)
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE players, songs CASCADE"))
        await Catalog(make_sessions(engine)).add(SONG, SongDoc(title="Paper Lanterns"), status="completed")
        await engine.dispose()

    asyncio.run(wipe_and_seed())
    with TestClient(importlib.import_module("main").app, base_url=f"http://{HOST}") as client:
        found = Singers(client)
        for singer, name in (("ann", "Ann"), ("bob", "Bob")):
            assert getattr(found, singer).post("/api/v1/players", json={"name": name, "password": PASSWORD}).status_code == 201
        yield found


def upload_trace(client: TestClient) -> str:
    res = client.post(TRACES, json=synthetic_trace())
    assert res.status_code == 201
    return str(res.json()["trace_id"])


def test_a_singer_lists_reads_and_deletes_only_their_own_traces(singers: Singers) -> None:
    ann_trace = upload_trace(singers.ann)
    bob_trace = upload_trace(singers.bob)
    mine = "/api/v1/me/pitch-traces"

    assert [t["trace_id"] for t in singers.ann.get(mine).json()["traces"]] == [ann_trace]
    assert [t["trace_id"] for t in singers.bob.get(mine).json()["traces"]] == [bob_trace]
    assert singers.ann.get(f"{mine}/{ann_trace}").json() == synthetic_trace()

    # Bob reaches nothing of Ann's: 404, the same answer as for a trace that does not exist
    assert singers.bob.get(f"{mine}/{ann_trace}").status_code == 404
    assert singers.bob.delete(f"{mine}/{ann_trace}").status_code == 404
    assert singers.bob.get(f"{TRACES}/{ann_trace}").status_code == 401, "the coordinator's route is not a player's"
    assert singers.ann.get(f"{mine}/{ann_trace}").status_code == 200, "still there"

    assert singers.ann.delete(f"{mine}/{ann_trace}").status_code == 204
    assert singers.ann.get(f"{mine}/{ann_trace}").status_code == 404
    assert [t["trace_id"] for t in singers.bob.get(mine).json()["traces"]] == [bob_trace]


def test_the_api_key_still_lists_every_trace(singers: Singers) -> None:
    ids = {upload_trace(singers.ann), upload_trace(singers.bob)}
    listed = singers.ann.get(TRACES, headers=KEY).json()["traces"]
    assert {t["trace_id"] for t in listed} == ids
    assert {t["player_id"] for t in listed} != {None}, "each trace says whose it is"
    assert singers.ann.get(TRACES).status_code == 401


def test_a_singer_deletes_all_their_traces_and_only_theirs(singers: Singers) -> None:
    upload_trace(singers.ann)
    upload_trace(singers.ann)
    bob_trace = upload_trace(singers.bob)
    res = singers.ann.delete("/api/v1/me/pitch-traces")
    assert (res.status_code, res.json()) == (200, {"deleted": 2})
    assert singers.ann.get("/api/v1/me/pitch-traces").json() == {"traces": []}
    assert [t["trace_id"] for t in singers.bob.get("/api/v1/me/pitch-traces").json()["traces"]] == [bob_trace]
    assert json.loads(singers.ann.get(TRACES, headers=KEY).text)["traces"][0]["trace_id"] == bob_trace


def test_own_trace_routes_need_a_sign_in_and_the_same_origin(singers: Singers) -> None:
    trace_id = upload_trace(singers.ann)
    anonymous = singers.nobody
    for method, url in (
        ("GET", "/api/v1/me/pitch-traces"),
        ("DELETE", "/api/v1/me/pitch-traces"),
        ("DELETE", f"/api/v1/me/pitch-traces/{trace_id}"),
    ):
        assert anonymous.request(method, url).status_code == 401
    evil = {"Origin": "https://evil.example"}
    assert singers.ann.delete(f"/api/v1/me/pitch-traces/{trace_id}", headers=evil).status_code == 403
    assert singers.ann.delete("/api/v1/me/pitch-traces", headers=evil).status_code == 403
    assert singers.ann.get(f"/api/v1/me/pitch-traces/{trace_id}").status_code == 200


# recordings ------------------------------------------------------------------------------------------------------

RECORDINGS = "/api/v1/recordings"


def upload_take(client: TestClient) -> str:
    res = client.post(RECORDINGS, params={"song_id": SONG}, content=synthetic_take(), headers={"Content-Type": "audio/wav"})
    assert res.status_code == 201
    return str(res.json()["recording_id"])


def test_a_second_singer_cannot_list_read_or_delete_a_recording(singers: Singers) -> None:
    take = upload_take(singers.ann)
    mine = "/api/v1/me/recordings"

    assert singers.bob.get(mine).json() == {"recordings": []}
    assert singers.bob.get(mine, params={"song_id": SONG}).json() == {"recordings": []}
    assert singers.bob.get(f"{RECORDINGS}/{take}").status_code == 404
    assert singers.bob.get(f"{RECORDINGS}/{take}", headers={"Range": "bytes=0-9"}).status_code == 404
    assert singers.bob.delete(f"{RECORDINGS}/{take}").status_code == 404
    assert singers.nobody.get(f"{RECORDINGS}/{take}").status_code == 401
    assert singers.nobody.get(mine).status_code == 401
    assert singers.nobody.delete(f"{RECORDINGS}/{take}").status_code == 401

    assert [r["recording_id"] for r in singers.ann.get(mine).json()["recordings"]] == [take]
    assert singers.ann.get(f"{RECORDINGS}/{take}").content == synthetic_take()
    assert singers.ann.delete(f"{RECORDINGS}/{take}").status_code == 204


def test_the_same_id_under_two_singers_is_two_takes(singers: Singers) -> None:
    """Keys start with the player's id, so Bob cannot name his way to Ann's object."""
    take = upload_take(singers.ann)
    assert singers.bob.get(f"{RECORDINGS}/{take}").status_code == 404
    assert singers.ann.get(f"{RECORDINGS}/{take}").status_code == 200


@pytest.mark.parametrize("bad", [bad for bad in BAD_IDS if bad and "\n" not in bad], ids=repr)
def test_a_recording_id_that_is_not_hex_is_refused_over_http(singers: Singers, bad: str) -> None:
    assert singers.ann.get(f"{RECORDINGS}/{bad}").status_code == 404
    assert singers.ann.delete(f"{RECORDINGS}/{bad}").status_code == 404


def test_a_singer_deletes_all_their_recordings_and_only_theirs(singers: Singers) -> None:
    upload_take(singers.ann)
    upload_take(singers.ann)
    bobs = upload_take(singers.bob)
    res = singers.ann.delete("/api/v1/me/recordings")
    assert (res.status_code, res.json()) == (200, {"deleted": 2})
    assert singers.ann.get("/api/v1/me/recordings").json() == {"recordings": []}
    assert [r["recording_id"] for r in singers.bob.get("/api/v1/me/recordings").json()["recordings"]] == [bobs]
    assert singers.bob.get(f"{RECORDINGS}/{bobs}").content == synthetic_take()


def test_deleting_all_recordings_needs_a_sign_in_and_the_same_origin(singers: Singers) -> None:
    take = upload_take(singers.ann)
    assert singers.nobody.delete("/api/v1/me/recordings").status_code == 401
    assert singers.ann.delete("/api/v1/me/recordings", headers={"Origin": "https://evil.example"}).status_code == 403
    assert singers.ann.get(f"{RECORDINGS}/{take}").status_code == 200


# performances ----------------------------------------------------------------------------------------------------


def sing(client: TestClient, score: int) -> str:
    res = client.post("/api/v1/performances", json={"song_id": SONG, "score": score, "details": {"streak": 3}})
    assert res.status_code == 201
    return str(res.json()["performance_id"])


def test_a_singers_history_is_their_own(singers: Singers) -> None:
    ann_score = sing(singers.ann, 80)
    bob_score = sing(singers.bob, 60)
    ann = singers.ann.get("/api/v1/me/performances").json()["performances"]
    bob = singers.bob.get("/api/v1/me/performances").json()["performances"]
    assert [p["performance_id"] for p in ann] == [ann_score]
    assert [p["performance_id"] for p in bob] == [bob_score]
    assert singers.nobody.get("/api/v1/me/performances").status_code == 401


def test_the_leaderboard_is_public_and_shows_only_name_and_best_score(singers: Singers) -> None:
    sing(singers.ann, 80)
    sing(singers.ann, 50)
    sing(singers.bob, 60)
    entries = singers.nobody.get(f"/api/v1/songs/{SONG}/leaderboard").json()["entries"]
    assert [(e["name"], e["score"]) for e in entries] == [("Ann", 80), ("Bob", 60)]
    assert {key for e in entries for key in e} == {"player_id", "name", "score", "at"}, "no details, no other scores"


def test_a_singer_deletes_one_of_their_scores_and_never_anothers(singers: Singers) -> None:
    ann_score = sing(singers.ann, 80)
    bob_score = sing(singers.bob, 60)
    mine = "/api/v1/me/performances"
    assert singers.bob.delete(f"{mine}/{ann_score}").status_code == 404
    assert singers.bob.delete(f"{mine}/not-a-uuid").status_code == 404
    assert singers.nobody.delete(f"{mine}/{ann_score}").status_code == 401
    assert singers.ann.delete(f"{mine}/{ann_score}", headers={"Origin": "https://evil.example"}).status_code == 403
    assert [p["performance_id"] for p in singers.ann.get(mine).json()["performances"]] == [ann_score]

    assert singers.ann.delete(f"{mine}/{ann_score}").status_code == 204
    assert singers.ann.get(mine).json() == {"performances": []}
    assert singers.ann.delete(f"{mine}/{ann_score}").status_code == 404
    assert [p["performance_id"] for p in singers.bob.get(mine).json()["performances"]] == [bob_score]


def test_a_singer_deletes_all_their_scores_and_only_theirs(singers: Singers) -> None:
    sing(singers.ann, 80)
    sing(singers.ann, 50)
    bob_score = sing(singers.bob, 60)
    assert singers.nobody.delete("/api/v1/me/performances").status_code == 401
    assert singers.ann.delete("/api/v1/me/performances", headers={"Origin": "https://evil.example"}).status_code == 403
    res = singers.ann.delete("/api/v1/me/performances")
    assert (res.status_code, res.json()) == (200, {"deleted": 2})
    assert singers.ann.get("/api/v1/me/performances").json() == {"performances": []}
    assert [p["performance_id"] for p in singers.bob.get("/api/v1/me/performances").json()["performances"]] == [bob_score]
    board = singers.nobody.get(f"/api/v1/songs/{SONG}/leaderboard").json()["entries"]
    assert [e["name"] for e in board] == ["Bob"], "a deleted score leaves the board"


# the buckets ------------------------------------------------------------------------------------------------------


def test_the_recordings_and_traces_buckets_refuse_unsigned_requests(singers: Singers, minio: MinioServer) -> None:
    """MinIO answers an unsigned GET with 403 for a trace and for a take: no bucket policy makes either public."""
    settings = get_settings()
    trace = PitchTraceStore.trace_key(upload_trace(singers.ann))
    take = upload_take(singers.ann)
    player_id = singers.ann.get("/api/v1/me/recordings").json()["recordings"][0]["player_id"]
    for bucket, key in (
        (settings.pitch_traces_bucket, trace),
        (settings.recordings_bucket, RecordingStore.media_key(player_id, take)),
        (settings.recordings_bucket, RecordingStore.info_key(player_id, take)),
    ):
        assert httpx.get(f"http://{minio.endpoint}/{bucket}/{key}").status_code == 403, key
        assert httpx.get(f"http://{minio.endpoint}/{bucket}").status_code == 403, "no listing either"


@pytest.mark.parametrize("suffix", ["\n", " "])
def test_a_song_id_followed_by_anything_is_refused_by_the_routes(singers: Singers, suffix: str) -> None:
    """a compiled pattern runs under Python re, where $ also matches before a trailing newline."""
    bad = SONG + suffix
    upload = singers.ann.post(RECORDINGS, params={"song_id": bad}, content=b"x", headers={"Content-Type": "audio/wav"})
    assert upload.status_code == 422
    assert singers.ann.get("/api/v1/me/recordings", params={"song_id": bad}).status_code == 422
    assert singers.ann.post("/api/v1/performances", json={"song_id": bad, "score": 5}).status_code == 422

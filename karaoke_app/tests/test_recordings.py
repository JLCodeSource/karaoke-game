"""Recordings: a take stored under the player's account, listed, played with Range, deleted (real Postgres for accounts)."""

import asyncio
import importlib
import io
import secrets
import uuid
import wave
from collections.abc import AsyncIterator, Iterator

import pytest
from fakes import FakeStorage
from fastapi.testclient import TestClient
from sqlalchemy import text

from db import make_engine
from recordings import EmptyError, RecordingStore, TooLargeError
from settings import get_settings
from shared.utils.synth_clip import render_clip
from shares import ShareStore

PASSWORD = secrets.token_urlsafe(16)
SONG = str(uuid.uuid4())


def synthetic_take() -> bytes:
    """A few seconds of synthesised sound as a WAV: stands in for what a phone's MediaRecorder sends."""
    samples = (render_clip() * 32767).astype("<i2").tobytes()
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(22050)
        wav.writeframes(samples)
    return out.getvalue()


class StreamSource:
    """A recording source fed from a test stream, as the phone connection will feed one."""

    def __init__(self, data: bytes, content_type: str = "audio/wav", piece: int = 4096) -> None:
        self.content_type = content_type
        self._data = data
        self._piece = piece

    async def chunks(self) -> AsyncIterator[bytes]:
        for i in range(0, len(self._data), self._piece):
            yield self._data[i : i + self._piece]


# the store, on its own ---------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_save_list_get_delete_and_privacy() -> None:
    store = RecordingStore(FakeStorage(), "recs", max_bytes=10_000_000)
    take = synthetic_take()
    info = await store.save("ann", SONG, "audio", StreamSource(take), offset_ms=250)
    assert (info.size, info.offset_ms, info.kind) == (len(take), 250, "audio")
    assert await store.get_media("ann", info.recording_id) == take
    assert [i.recording_id for i in await store.list_for("ann")] == [info.recording_id]
    assert await store.list_for("ann", str(uuid.uuid4())) == []
    assert await store.list_for("bob") == [], "only the owner's takes"
    assert await store.get_info("bob", info.recording_id) is None
    assert not await store.delete("bob", info.recording_id)
    assert await store.delete("ann", info.recording_id)
    assert await store.list_for("ann") == []


@pytest.mark.asyncio
async def test_list_can_be_narrowed_to_videos() -> None:
    store = RecordingStore(FakeStorage(), "recs", max_bytes=10_000_000)
    audio = await store.save("ann", SONG, "audio", StreamSource(b"a" * 10, "audio/webm"))
    video = await store.save("ann", SONG, "video", StreamSource(b"v" * 10, "video/webm"))
    assert {i.recording_id for i in await store.list_for("ann")} == {audio.recording_id, video.recording_id}
    assert [i.recording_id for i in await store.list_for("ann", kind="video")] == [video.recording_id]
    assert [i.recording_id for i in await store.list_for("ann", kind="audio")] == [audio.recording_id]


@pytest.mark.asyncio
async def test_limits() -> None:
    store = RecordingStore(FakeStorage(), "recs", max_bytes=100)
    with pytest.raises(TooLargeError):
        await store.save("ann", SONG, "audio", StreamSource(b"x" * 101))
    with pytest.raises(EmptyError):
        await store.save("ann", SONG, "audio", StreamSource(b""))


# over HTTP ---------------------------------------------------------------------------------------------------


@pytest.fixture
def api(database_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    async def wipe() -> None:
        engine = make_engine(database_url)
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE players CASCADE"))
        await engine.dispose()

    monkeypatch.setenv("DATABASE_URL", database_url)
    deps = importlib.import_module("deps")
    app = importlib.import_module("main").app
    store = RecordingStore(FakeStorage(), get_settings().recordings_bucket, 1_000_000)
    app.dependency_overrides[deps.get_recordings] = lambda: store
    app.dependency_overrides[deps.get_shares] = lambda: ShareStore(store.storage, store.bucket)
    asyncio.run(wipe())
    with TestClient(app, base_url="http://game.test") as client:
        yield client
    app.dependency_overrides.pop(deps.get_recordings, None)
    app.dependency_overrides.pop(deps.get_shares, None)


def sign_in_as(api: TestClient, name: str) -> None:
    api.cookies.clear()
    api.post("/api/v1/players", json={"name": name, "password": PASSWORD})


def upload(api: TestClient, data: bytes, **params: str) -> int:
    res = api.post(
        "/api/v1/recordings",
        params={"song_id": SONG, **params},
        content=data,
        headers={"Content-Type": "audio/webm;codecs=opus"},
    )
    return res.status_code


def test_upload_list_play_with_range_and_delete(api: TestClient) -> None:
    sign_in_as(api, "Ann")
    take = synthetic_take()
    res = api.post(
        "/api/v1/recordings",
        params={"song_id": SONG, "kind": "video", "offset_ms": 120},
        content=take,
        headers={"Content-Type": "video/webm;codecs=vp8,opus"},
    )
    assert res.status_code == 201
    info = res.json()
    assert (info["kind"], info["offset_ms"], info["size"]) == ("video", 120, len(take))

    mine = api.get("/api/v1/me/recordings", params={"song_id": SONG}).json()["recordings"]
    assert [r["recording_id"] for r in mine] == [info["recording_id"]]

    whole = api.get(f"/api/v1/recordings/{info['recording_id']}")
    assert whole.content == take
    assert whole.headers["content-type"].startswith("video/webm")
    part = api.get(f"/api/v1/recordings/{info['recording_id']}", headers={"Range": "bytes=0-9"})
    assert (part.status_code, part.content) == (206, take[:10])

    assert api.delete(f"/api/v1/recordings/{info['recording_id']}").status_code == 204
    assert api.get(f"/api/v1/recordings/{info['recording_id']}").status_code == 404
    assert api.get("/api/v1/me/recordings").json() == {"recordings": []}


def test_takes_are_private_to_their_owner(api: TestClient) -> None:
    sign_in_as(api, "Ann")
    assert upload(api, synthetic_take()) == 201
    rec_id = api.get("/api/v1/me/recordings").json()["recordings"][0]["recording_id"]
    sign_in_as(api, "Bob")
    assert api.get("/api/v1/me/recordings").json() == {"recordings": []}
    assert api.get(f"/api/v1/recordings/{rec_id}").status_code == 404
    assert api.delete(f"/api/v1/recordings/{rec_id}").status_code == 404
    api.cookies.clear()
    assert api.get(f"/api/v1/recordings/{rec_id}").status_code == 401
    assert api.get("/api/v1/me/recordings").status_code == 401
    assert upload(api, b"abc") == 401


def test_another_players_delete_leaves_the_owners_takes(api: TestClient) -> None:
    sign_in_as(api, "Ann")
    assert upload(api, synthetic_take()) == 201
    rec_id = api.get("/api/v1/me/recordings").json()["recordings"][0]["recording_id"]
    sign_in_as(api, "Bob")
    assert upload(api, synthetic_take()) == 201
    assert api.delete(f"/api/v1/recordings/{rec_id}").status_code == 404
    assert api.delete("/api/v1/me/recordings").json() == {"deleted": 1}, "Bob's delete-all removes only his own take"
    api.cookies.clear()
    assert api.post("/api/v1/sessions", json={"name": "Ann", "password": PASSWORD}).status_code == 200
    assert [r["recording_id"] for r in api.get("/api/v1/me/recordings").json()["recordings"]] == [rec_id]
    assert api.get(f"/api/v1/recordings/{rec_id}").status_code == 200


def test_refusals(api: TestClient) -> None:
    sign_in_as(api, "Ann")
    assert upload(api, b"") == 422
    assert upload(api, b"x" * 1_000_001) == 413
    assert upload(api, b"abc", kind="film") == 422
    assert (
        api.post(
            "/api/v1/recordings", params={"song_id": "nope"}, content=b"abc", headers={"Content-Type": "audio/wav"}
        ).status_code
        == 422
    )
    assert (
        api.post(
            "/api/v1/recordings", params={"song_id": SONG}, content=b"abc", headers={"Content-Type": "text/html"}
        ).status_code
        == 415
    )
    assert api.get("/api/v1/recordings/..%2Fother").status_code == 404
    other_site = {"Origin": "http://evil.test", "Content-Type": "audio/wav"}
    assert api.post("/api/v1/recordings", params={"song_id": SONG}, content=b"abc", headers=other_site).status_code == 403


def test_a_video_take_is_video_and_can_be_listed_apart(api: TestClient) -> None:
    sign_in_as(api, "Ann")
    take = synthetic_take()
    assert upload(api, take) == 201  # an audio take
    headers = {"Content-Type": "video/webm;codecs=vp8,opus"}
    sound_as_video = api.post(
        "/api/v1/recordings", params={"song_id": SONG, "kind": "video"}, content=take, headers={"Content-Type": "audio/webm"}
    )
    assert sound_as_video.status_code == 415, "a take called video must be a video type"
    assert (
        api.post("/api/v1/recordings", params={"song_id": SONG, "kind": "video"}, content=take, headers=headers).status_code
        == 201
    )
    videos = api.get("/api/v1/me/recordings", params={"kind": "video"}).json()["recordings"]
    assert [r["kind"] for r in videos] == ["video"]
    assert sorted(r["kind"] for r in api.get("/api/v1/me/recordings").json()["recordings"]) == ["audio", "video"]
    assert api.get("/api/v1/me/recordings", params={"kind": "film"}).status_code == 422
    assert api.delete("/api/v1/me/recordings").json() == {"deleted": 2}, "delete-all covers videos"

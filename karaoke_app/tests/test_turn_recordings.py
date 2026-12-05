"""A turn's performance video belongs to the turn's account, not to whoever is signed in on the TV
(karaoke-video-singer-identity; docs/api.md "Whose a turn is"). Real Postgres for the queue and accounts."""

import asyncio
import importlib
import secrets
import uuid
from collections.abc import Iterator

import httpx2
import pytest
from conftest import HOST_SESSION
from fakes import FakeStorage
from fastapi.testclient import TestClient
from sqlalchemy import text

from catalog import Catalog, SongDoc
from db import make_engine, make_sessions
from recordings import RecordingStore
from settings import get_settings

PASSWORD = secrets.token_urlsafe(16)
VIDEO = bytes(range(256)) * 8  # invented bytes stand in for a video: the route never decodes it


@pytest.fixture
def song_id(database_url: str) -> str:
    song = str(uuid.uuid4())

    async def seed() -> None:
        engine = make_engine(database_url)
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE songs, players CASCADE"))
        await Catalog(make_sessions(engine)).add(
            song, SongDoc(title="Paper Lanterns", artist="The Invented Band"), status="completed"
        )
        await engine.dispose()

    asyncio.run(seed())
    return song


@pytest.fixture
def api(database_url: str, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> Iterator[TestClient]:
    request.getfixturevalue("song_id")  # the song must exist before a turn can queue it
    monkeypatch.setenv("DATABASE_URL", database_url)
    deps = importlib.import_module("deps")
    app = importlib.import_module("main").app
    store = RecordingStore(FakeStorage(), get_settings().recordings_bucket, 1_000_000)
    app.dependency_overrides[deps.get_recordings] = lambda: store
    with TestClient(app, base_url="http://game.test") as client:
        yield client
    app.dependency_overrides.pop(deps.get_recordings, None)


def as_player(api: TestClient, name: str) -> None:
    api.cookies.clear()
    if api.post("/api/v1/players", json={"name": name, "password": PASSWORD}).status_code != 201:
        api.post("/api/v1/sessions", json={"name": name, "password": PASSWORD})


def queue_turn(api: TestClient, song_id: str, singers: list[str]) -> str:
    response = api.post("/api/v1/queue", json={"song_id": song_id, "singers": singers})
    assert response.status_code == 201, response.text
    return str(response.json()["entry_id"])


def tv_saves_video(
    api: TestClient, entry_id: str, content_type: str = "video/webm", *, host_on_tv: bool = True
) -> httpx2.Response:
    """The TV sends a turn's video, with a host signed in on it (and nobody else) unless ``host_on_tv`` is False."""
    api.cookies.clear()
    return api.post(
        f"/api/v1/queue/{entry_id}/recording",
        params={"offset_ms": 40},
        content=VIDEO,
        headers={"Content-Type": content_type, **(HOST_SESSION if host_on_tv else {})},
    )


def videos_of(api: TestClient, name: str) -> list[dict[str, object]]:
    as_player(api, name)
    found: list[dict[str, object]] = api.get("/api/v1/me/recordings", params={"kind": "video"}).json()["recordings"]
    return found


def test_the_video_goes_to_the_turns_account_not_the_host_on_the_tv(api: TestClient, song_id: str) -> None:
    as_player(api, "Ann")
    entry = queue_turn(api, song_id, ["Ann"])
    api.post("/api/v1/queue/next")
    saved = tv_saves_video(api, entry)  # the host signed in on the TV only vouches for the screen
    assert saved.status_code == 201, saved.text
    assert saved.json() == {"saved": True}
    assert videos_of(api, "Bob") == []
    [video] = videos_of(api, "Ann")
    assert (video["kind"], video["song_id"], video["offset_ms"], video["entry_id"]) == ("video", song_id, 40, entry)
    assert api.get(f"/api/v1/recordings/{video['recording_id']}").content == VIDEO


def test_with_no_host_on_the_tv_nothing_is_kept(api: TestClient, song_id: str) -> None:
    as_player(api, "Ann")
    entry = queue_turn(api, song_id, ["Ann", "Cal"])  # a duet: Ann queued it signed in; Cal is a guest
    api.post("/api/v1/queue/next")
    refused = tv_saves_video(api, entry, host_on_tv=False)  # anyone on the party's network could send this
    assert refused.status_code == 401
    assert "host" in refused.json()["detail"]
    assert videos_of(api, "Ann") == []
    assert tv_saves_video(api, entry).status_code == 201, "a host's TV still can, and the duet's video is Ann's"
    assert len(videos_of(api, "Ann")) == 1


def test_a_turn_with_no_account_keeps_no_video(api: TestClient, song_id: str) -> None:
    as_player(api, "Bob")
    named_someone_else = queue_turn(api, song_id, ["Ann"])  # Bob queued it, but isn't singing: nobody's turn
    api.cookies.clear()
    anyones = queue_turn(api, song_id, ["Bob"])  # nobody signed in queued it, though it names Bob
    api.post("/api/v1/queue/next")
    assert tv_saves_video(api, named_someone_else).status_code == 409
    api.post("/api/v1/queue/next")
    assert tv_saves_video(api, anyones).status_code == 409
    assert videos_of(api, "Bob") == []


def test_one_video_per_turn_once_it_is_sung_and_only_a_video(api: TestClient, song_id: str) -> None:
    as_player(api, "Ann")
    entry = queue_turn(api, song_id, ["Ann"])
    api.cookies.clear()
    assert tv_saves_video(api, entry).status_code == 409, "not before it is sung"
    api.post("/api/v1/queue/next")
    assert tv_saves_video(api, entry, "audio/webm").status_code == 415
    other_site = api.post(
        f"/api/v1/queue/{entry}/recording",
        content=VIDEO,
        headers={"Content-Type": "video/webm", "Origin": "https://evil.example", **HOST_SESSION},
    )
    assert other_site.status_code == 403
    assert tv_saves_video(api, entry).status_code == 201
    assert tv_saves_video(api, entry).status_code == 409, "once"
    assert tv_saves_video(api, str(uuid.uuid4())).status_code == 404
    assert tv_saves_video(api, "not-a-turn").status_code == 404
    assert len(videos_of(api, "Ann")) == 1


def test_the_queue_says_which_turns_can_keep_a_video_but_not_whose(api: TestClient, song_id: str) -> None:
    as_player(api, "Ann")
    anns = queue_turn(api, song_id, ["Ann"])
    nobodys = queue_turn(api, song_id, ["Dee"])  # Ann queued it for someone else
    api.cookies.clear()  # the TV, signed in or not, sees the same
    turns = {turn["entry_id"]: turn for turn in api.get("/api/v1/queue").json()["turns"]}
    assert (turns[anns]["has_account"], turns[nobodys]["has_account"]) == (True, False)
    assert "player_id" not in turns[anns]  # whose it is stays on the server

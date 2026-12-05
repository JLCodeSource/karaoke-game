"""Share links over HTTP: the owner makes, lists and revokes them; anyone with the link watches that one recording
(karaoke-video-share-link; real Postgres for accounts)."""

import asyncio
import importlib
import secrets
import uuid
from collections.abc import Iterator

import pytest
from fakes import FakeStorage
from fastapi.testclient import TestClient
from sqlalchemy import text

from db import make_engine
from recordings import RecordingStore
from settings import get_settings
from shares import ShareStore
from store import list_names

PASSWORD = secrets.token_urlsafe(16)
SONG = str(uuid.uuid4())
TAKE = bytes(range(256)) * 40  # invented bytes stand in for a video: the routes never decode it


@pytest.fixture
def storage() -> FakeStorage:
    return FakeStorage()


@pytest.fixture
def api(database_url: str, monkeypatch: pytest.MonkeyPatch, storage: FakeStorage) -> Iterator[TestClient]:
    async def wipe() -> None:
        engine = make_engine(database_url)
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE players CASCADE"))
        await engine.dispose()

    monkeypatch.setenv("DATABASE_URL", database_url)
    deps = importlib.import_module("deps")
    app = importlib.import_module("main").app
    bucket = get_settings().recordings_bucket
    app.dependency_overrides[deps.get_recordings] = lambda: RecordingStore(storage, bucket, 1_000_000)
    app.dependency_overrides[deps.get_shares] = lambda: ShareStore(storage, bucket)
    asyncio.run(wipe())
    with TestClient(app, base_url="http://game.test") as client:
        yield client
    app.dependency_overrides.pop(deps.get_recordings, None)
    app.dependency_overrides.pop(deps.get_shares, None)


def sign_up(api: TestClient, name: str) -> None:
    api.cookies.clear()
    assert api.post("/api/v1/players", json={"name": name, "password": PASSWORD}).status_code == 201


def record(api: TestClient) -> str:
    res = api.post(
        "/api/v1/recordings",
        params={"song_id": SONG, "kind": "video"},
        content=TAKE,
        headers={"Content-Type": "video/webm"},
    )
    assert res.status_code == 201
    return str(res.json()["recording_id"])


def share(api: TestClient, rec_id: str, **body: object) -> dict[str, object]:
    res = api.post(f"/api/v1/recordings/{rec_id}/shares", json=body)
    assert res.status_code == 201, res.text
    made: dict[str, object] = res.json()
    return made


def share_id_of(made: dict[str, object]) -> str:
    share = made["share"]
    assert isinstance(share, dict)
    return str(share["share_id"])


def test_the_owner_makes_a_link_that_plays_the_recording_to_anyone(api: TestClient) -> None:
    sign_up(api, "Ann")
    rec_id = record(api)
    made = share(api, rec_id)
    token = str(made["token"])
    assert made["path"] == f"/watch.html#{token}", "the token rides in the fragment, which browsers never send"
    api.cookies.clear()  # the viewer is not signed in
    seen = api.get(f"/api/v1/shared/{token}")
    assert seen.status_code == 200
    assert seen.json() == {
        "kind": "video",
        "content_type": "video/webm",
        "created_at": pytest.approx(seen.json()["created_at"]),
    }
    whole = api.get(f"/api/v1/shared/{token}/media")
    assert (whole.status_code, whole.content) == (200, TAKE)
    assert whole.headers["content-type"].startswith("video/webm")
    part = api.get(f"/api/v1/shared/{token}/media", headers={"Range": "bytes=0-9"})
    assert (part.status_code, part.content) == (206, TAKE[:10])


def test_the_viewer_learns_nothing_about_the_owner_or_their_other_recordings(api: TestClient) -> None:
    sign_up(api, "Ann")
    rec_id = record(api)
    token = str(share(api, rec_id)["token"])
    api.cookies.clear()
    body = api.get(f"/api/v1/shared/{token}").text
    assert "Ann" not in body
    assert rec_id not in body
    assert "player" not in body
    assert api.get("/api/v1/me/recordings").status_code == 401


def test_only_the_owner_shares_lists_and_revokes(api: TestClient) -> None:
    sign_up(api, "Ann")
    rec_id = record(api)
    made = share(api, rec_id)
    share_id = share_id_of(made)
    listed = api.get(f"/api/v1/recordings/{rec_id}/shares").json()["shares"]
    assert [s["share_id"] for s in listed] == [share_id]
    assert "token" not in listed[0], "a link is shown once, when it is made"
    sign_up(api, "Bob")
    assert api.post(f"/api/v1/recordings/{rec_id}/shares", json={}).status_code == 404
    assert api.get(f"/api/v1/recordings/{rec_id}/shares").status_code == 404
    assert api.delete(f"/api/v1/shares/{share_id}").status_code == 404
    assert api.get(f"/api/v1/shared/{made['token']}").status_code == 200, "Bob's attempt revoked nothing"
    api.cookies.clear()
    assert api.post(f"/api/v1/recordings/{rec_id}/shares", json={}).status_code == 401
    assert api.delete(f"/api/v1/shares/{share_id}").status_code == 401


def test_a_revoked_link_and_a_deleted_recording_stop_playing(api: TestClient) -> None:
    sign_up(api, "Ann")
    rec_id = record(api)
    first = share(api, rec_id)
    second = share(api, rec_id)
    assert api.delete(f"/api/v1/shares/{share_id_of(first)}").status_code == 204
    assert api.get(f"/api/v1/shared/{first['token']}").status_code == 404
    assert api.get(f"/api/v1/shared/{first['token']}/media").status_code == 404
    assert api.get(f"/api/v1/shared/{second['token']}").status_code == 200
    assert api.delete(f"/api/v1/recordings/{rec_id}").status_code == 204
    assert api.get(f"/api/v1/shared/{second['token']}").status_code == 404
    assert api.get(f"/api/v1/shared/{second['token']}/media").status_code == 404


async def share_objects(storage: FakeStorage) -> list[str]:
    return sorted(n for n in await list_names(storage, get_settings().recordings_bucket) if n and n.startswith("share."))


def test_deleting_a_recording_removes_its_share_links_from_the_bucket(api: TestClient, storage: FakeStorage) -> None:
    sign_up(api, "Ann")
    doomed, kept = record(api), record(api)
    share(api, doomed)
    share(api, doomed, expires_in_days=1)
    share(api, kept)
    assert len(asyncio.run(share_objects(storage))) == 3
    assert api.delete(f"/api/v1/recordings/{doomed}").status_code == 204
    assert len(asyncio.run(share_objects(storage))) == 1, "only the other recording's share is left"
    assert len(api.get(f"/api/v1/recordings/{kept}/shares").json()["shares"]) == 1


def test_deleting_all_of_ones_recordings_removes_ones_share_links_only(api: TestClient, storage: FakeStorage) -> None:
    sign_up(api, "Bob")
    share(api, record(api))
    sign_up(api, "Ann")
    share(api, record(api))
    share(api, record(api))
    assert len(asyncio.run(share_objects(storage))) == 3
    assert api.delete("/api/v1/me/recordings").json() == {"deleted": 2}
    assert len(asyncio.run(share_objects(storage))) == 1, "only Bob's share is left"


def test_a_link_may_expire_after_whole_days(api: TestClient) -> None:
    sign_up(api, "Ann")
    rec_id = record(api)
    made = share(api, rec_id, expires_in_days=7)
    info = made["share"]
    assert isinstance(info, dict)
    assert info["expires_at"] == pytest.approx(info["created_at"] + 7 * 86400)
    assert share(api, rec_id)["share"] is not None
    for bad in (0, 366, "soon"):
        assert api.post(f"/api/v1/recordings/{rec_id}/shares", json={"expires_in_days": bad}).status_code == 422


def test_unknown_or_malformed_tokens_are_not_found(api: TestClient) -> None:
    for token in ("x" * 43, "short", "a" * 300):
        assert api.get(f"/api/v1/shared/{token}").status_code == 404
        assert api.get(f"/api/v1/shared/{token}/media").status_code == 404


def test_another_sites_page_cannot_make_or_revoke_a_link(api: TestClient) -> None:
    sign_up(api, "Ann")
    rec_id = record(api)
    share_id = share_id_of(share(api, rec_id))
    evil = {"Origin": "http://evil.example"}
    assert api.post(f"/api/v1/recordings/{rec_id}/shares", json={}, headers=evil).status_code == 403
    assert api.delete(f"/api/v1/shares/{share_id}", headers=evil).status_code == 403

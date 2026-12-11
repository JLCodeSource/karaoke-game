"""Deleting an account removes the player and everything of theirs (karaoke-security-account-deletion).

The tests run on a real Postgres and MinIO (shared/testing/servers.py): after the delete, no table row and no object in
either private bucket is Ann's, and Bob's data is exactly as it was. See docs/security/sessions-passkeys.md.
"""

import asyncio
import secrets
import time

import httpx2
import pyotp
import pytest
from fastapi.testclient import TestClient
from minio.error import S3Error
from soft_authenticator import SoftAuthenticator
from sqlalchemy import text
from test_security_privacy import HOST, PASSWORD, SONG, Singers, upload_take, upload_trace
from test_security_privacy import singers as privacy_singers  # noqa: F401  # a fixture, found by its name

import players_routes
from db import make_engine, make_sessions
from players import Accounts
from players_routes import LoginLimiter
from settings import get_settings
from shared.utils.minio import MinioClient

ME = "/api/v1/me"
WRONG_PASSWORD = secrets.token_urlsafe(16)
PLAYER_TABLES = ("credentials", "player_sessions", "performances")


@pytest.fixture
def duo(request: pytest.FixtureRequest) -> Singers:
    """Ann and Bob, signed up on the real servers (the ``singers`` fixture of test_security_privacy.py)."""
    duo: Singers = request.getfixturevalue("privacy_singers")
    return duo


def delete_account(client: TestClient, **proof: str) -> httpx2.Response:
    return client.request("DELETE", ME, json=proof)


def score(client: TestClient) -> None:
    assert client.post("/api/v1/performances", json={"song_id": SONG, "score": 77}).status_code == 201


def share(client: TestClient, recording_id: str) -> None:
    """A share link to the recording: an object of its own in the recordings bucket (share.<sha256>.json)."""
    assert client.post(f"/api/v1/recordings/{recording_id}/shares", json={}).status_code == 201


def rows_of(database_url: str, player_id: str) -> dict[str, int]:
    """How many rows each table holds for the player (``players`` itself included)."""

    async def count() -> dict[str, int]:
        engine = make_engine(database_url)
        async with engine.connect() as conn:
            found = {
                "players": (
                    await conn.execute(text("SELECT count(*) FROM players WHERE player_id = :p"), {"p": player_id})
                ).scalar_one()
            }
            for table in PLAYER_TABLES:
                query = text(f"SELECT count(*) FROM {table} WHERE player_id = :p")  # noqa: S608  (a fixed table name)
                found[table] = (await conn.execute(query, {"p": player_id})).scalar_one()
        await engine.dispose()
        return found

    return asyncio.run(count())


def names_in_both_buckets(storage: MinioClient) -> set[str]:
    settings = get_settings()

    async def names() -> set[str]:
        found: set[str] = set()
        for bucket in (settings.recordings_bucket, settings.pitch_traces_bucket):
            try:
                found |= {f"{bucket}/{name}" for name in await storage.list_objects(bucket) if name}
            except S3Error as err:  # a bucket exists once something is first saved in it
                if err.code != "NoSuchBucket":
                    raise
        return found

    return asyncio.run(names())


def test_deleting_an_account_removes_all_of_it_and_nothing_of_anyone_else(
    duo: Singers, database_url: str, minio_storage: MinioClient
) -> None:
    share(duo.bob, upload_take(duo.bob))
    upload_trace(duo.bob)
    score(duo.bob)
    bobs_objects = names_in_both_buckets(minio_storage)
    ann_id, bob_id = duo.ann.get(ME).json()["player_id"], duo.bob.get(ME).json()["player_id"]
    for _ in range(2):
        share(duo.ann, upload_take(duo.ann))
        upload_trace(duo.ann)
    score(duo.ann)
    assert rows_of(database_url, ann_id) == {"players": 1, "credentials": 1, "player_sessions": 1, "performances": 1}

    gone = delete_account(duo.ann, password=PASSWORD)

    assert gone.status_code == 204
    assert 'karaoke_session=""' in gone.headers["set-cookie"] or "Max-Age=0" in gone.headers["set-cookie"]
    assert rows_of(database_url, ann_id) == {"players": 0, "credentials": 0, "player_sessions": 0, "performances": 0}
    assert names_in_both_buckets(minio_storage) == bobs_objects, (
        "Ann's recordings, share links and traces are gone, Bob's are not"
    )
    assert duo.ann.get(ME).status_code == 401
    assert duo.ann.post("/api/v1/sessions", json={"name": "Ann", "password": PASSWORD}).status_code == 401
    assert rows_of(database_url, bob_id) == {"players": 1, "credentials": 1, "player_sessions": 1, "performances": 1}
    assert duo.bob.get(ME).status_code == 200
    assert len(duo.bob.get("/api/v1/me/recordings").json()["recordings"]) == 1
    assert len(duo.bob.get("/api/v1/me/pitch-traces").json()["traces"]) == 1


def test_a_wrong_or_missing_password_deletes_nothing(duo: Singers, database_url: str, minio_storage: MinioClient) -> None:
    upload_take(duo.ann)
    before = names_in_both_buckets(minio_storage)
    ann_id = duo.ann.get(ME).json()["player_id"]

    assert delete_account(duo.ann, password=WRONG_PASSWORD).status_code == 403
    assert delete_account(duo.ann).status_code == 422

    assert duo.ann.get(ME).status_code == 200, "still signed in"
    assert rows_of(database_url, ann_id)["players"] == 1
    assert names_in_both_buckets(minio_storage) == before


def test_only_a_signed_in_player_from_this_site_can_delete(duo: Singers, database_url: str) -> None:
    ann_id = duo.ann.get(ME).json()["player_id"]
    assert delete_account(duo.nobody, password=PASSWORD).status_code == 401
    cross_site = duo.ann.request("DELETE", ME, json={"password": PASSWORD}, headers={"Origin": "https://evil.example"})
    assert cross_site.status_code == 403
    assert rows_of(database_url, ann_id)["players"] == 1


def switch_on_authenticator(client: TestClient) -> str:
    """Set up and confirm an authenticator app for the signed-in player; returns its secret."""
    secret = str(client.post(f"{ME}/totp").json()["secret"])
    assert client.post(f"{ME}/totp/confirm", json={"code": pyotp.TOTP(secret).now()}).status_code == 200
    return secret


def test_with_an_authenticator_app_a_fresh_code_is_needed_too(duo: Singers, database_url: str) -> None:
    ann_id = duo.ann.get(ME).json()["player_id"]
    secret = switch_on_authenticator(duo.ann)
    next_code = pyotp.TOTP(secret).at(time.time() + 30)  # the one confirming the app is used up

    without = delete_account(duo.ann, password=PASSWORD)
    assert without.status_code == 403
    assert without.json()["detail"]["code_required"] is True
    assert delete_account(duo.ann, password=PASSWORD, code="000000").status_code == 403
    assert rows_of(database_url, ann_id)["players"] == 1

    assert delete_account(duo.ann, password=PASSWORD, code=next_code).status_code == 204
    assert rows_of(database_url, ann_id)["players"] == 0


def test_wrong_proofs_are_slowed_down_like_failed_sign_ins(
    duo: Singers, database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(players_routes, "limiter", LoginLimiter(limit=2))
    ann_id = duo.ann.get(ME).json()["player_id"]
    assert [delete_account(duo.ann, password=WRONG_PASSWORD).status_code for _ in range(2)] == [403, 403]

    over = delete_account(duo.ann, password=PASSWORD)  # even the right password waits
    assert over.status_code == 429
    assert int(over.headers["Retry-After"]) >= 1
    assert rows_of(database_url, ann_id)["players"] == 1


# a passkey is the proof when that is how the player signs in --------------------------------------------------------

DELETE_OPTIONS = f"{ME}/delete/options"
DELETE_WITH_PASSKEY = f"{ME}/delete/passkey"


def add_passkey(client: TestClient) -> SoftAuthenticator:
    device = SoftAuthenticator(f"http://{HOST}", HOST)
    options = client.post("/api/v1/me/passkeys/options").json()
    assert client.post("/api/v1/me/passkeys", json={"credential": device.register(options)}).status_code == 200
    return device


def delete_with(client: TestClient, device: SoftAuthenticator) -> httpx2.Response:
    asked = client.post(DELETE_OPTIONS)
    assert asked.status_code == 200, asked.text
    return client.post(DELETE_WITH_PASSKEY, json={"credential": device.sign_in(asked.json())})


def test_a_passkey_proves_it_is_them_without_the_password(duo: Singers, database_url: str) -> None:
    ann_id = duo.ann.get(ME).json()["player_id"]
    device = add_passkey(duo.ann)

    gone = delete_with(duo.ann, device)

    assert gone.status_code == 204
    assert "karaoke_session" in gone.headers["set-cookie"]
    assert rows_of(database_url, ann_id) == {"players": 0, "credentials": 0, "player_sessions": 0, "performances": 0}
    assert duo.ann.get(ME).status_code == 401


def test_someone_elses_passkey_or_a_sign_in_challenge_deletes_nothing(duo: Singers, database_url: str) -> None:
    ann_id = duo.ann.get(ME).json()["player_id"]
    bobs_device = add_passkey(duo.bob)
    anns_device = add_passkey(duo.ann)

    assert delete_with(duo.ann, bobs_device).status_code == 403, "Bob's device cannot answer for Ann"
    sign_in_options = duo.ann.post("/api/v1/passkeys/options").json()
    reused = duo.ann.post(DELETE_WITH_PASSKEY, json={"credential": anns_device.sign_in(sign_in_options)})
    assert reused.status_code == 403, "an answer made for signing in is not a deletion"
    assert rows_of(database_url, ann_id)["players"] == 1

    assert delete_with(duo.ann, anns_device).status_code == 204


def test_the_passkey_routes_need_a_sign_in_and_the_same_origin_and_a_passkey(duo: Singers) -> None:
    assert duo.nobody.post(DELETE_OPTIONS).status_code == 401
    assert duo.nobody.post(DELETE_WITH_PASSKEY, json={"credential": {}}).status_code == 401
    cross_site = {"Origin": "https://evil.example"}
    assert duo.ann.post(DELETE_OPTIONS, headers=cross_site).status_code == 403
    assert duo.ann.post(DELETE_WITH_PASSKEY, json={"credential": {}}, headers=cross_site).status_code == 403
    assert duo.ann.post(DELETE_OPTIONS).status_code == 404, "no passkey to ask for"


# an administrator deletes the account (karaoke-admin-role) ---------------------------------------------------------


def make_nobody_an_admin(client: TestClient, database_url: str) -> None:
    """Sign a new player up in this browser, make them an administrator and sign them in with a passkey."""
    assert client.post("/api/v1/players", json={"name": "Root", "password": PASSWORD}).status_code == 201
    device = add_passkey(client)

    async def promote() -> None:
        engine = make_engine(database_url)
        await Accounts(make_sessions(engine)).promote_admin("Root")
        await engine.dispose()

    asyncio.run(promote())
    options = client.post("/api/v1/passkeys/options").json()
    assert client.post("/api/v1/passkeys/sign-in", json={"credential": device.sign_in(options)}).status_code == 200


def test_an_administrator_deleting_an_account_removes_all_of_it(
    duo: Singers, database_url: str, minio_storage: MinioClient
) -> None:
    upload_take(duo.bob)
    bobs_objects = names_in_both_buckets(minio_storage)
    ann_id = duo.ann.get(ME).json()["player_id"]
    share(duo.ann, upload_take(duo.ann))
    upload_trace(duo.ann)
    score(duo.ann)
    make_nobody_an_admin(duo.nobody, database_url)

    assert duo.nobody.delete(f"/api/v1/admin/players/{ann_id}").status_code == 204

    assert rows_of(database_url, ann_id) == {"players": 0, "credentials": 0, "player_sessions": 0, "performances": 0}
    assert names_in_both_buckets(minio_storage) == bobs_objects
    assert duo.ann.get(ME).status_code == 401
    assert duo.nobody.get(ME).status_code == 200, "the administrator is still signed in"


def test_the_only_administrator_cannot_delete_their_own_account(duo: Singers, database_url: str) -> None:
    make_nobody_an_admin(duo.nobody, database_url)
    admin_id = duo.nobody.get(ME).json()["player_id"]
    for response in (
        delete_account(duo.nobody, password=PASSWORD),
        duo.nobody.delete(f"/api/v1/admin/players/{admin_id}"),
    ):
        assert response.status_code == 409, response.text
        assert "only administrator" in response.json()["detail"]
    assert rows_of(database_url, admin_id)["players"] == 1

"""Who may call each of karaoke_app's routes (karaoke-security-api-auth; docs/security/api-auth.md).

* the API key is compared in constant time and never reaches the logs or an error body
* every destructive route refuses a request that has neither the API key nor a signed-in player's session
"""

import hmac
import logging

import pytest
from conftest import API_KEY
from fakes import FakeStorage
from fastapi import FastAPI
from fastapi.testclient import TestClient

from deps import get_pitch_traces, get_recordings
from pitch_traces import PitchTraceStore
from players import PlayerInfo
from players_routes import get_accounts
from recordings import RecordingStore

SONG = "00000000-0000-4000-8000-000000000001"
WRONG_KEY = "wrong-key-also-not-a-secret"


class NoOneSignedIn:
    """Accounts that know no session, so every request is from a stranger."""

    async def player_for(self, _token: str | None) -> PlayerInfo | None:
        return None


@pytest.fixture
def client(client: TestClient) -> TestClient:
    """The app with in-memory trace and recording stores as well (no MinIO needed)."""
    assert isinstance(client.app, FastAPI)
    overrides = client.app.dependency_overrides
    overrides[get_pitch_traces] = lambda: PitchTraceStore(FakeStorage(), "traces")
    overrides[get_recordings] = lambda: RecordingStore(FakeStorage(), "recordings", 1024)
    return client


@pytest.fixture
def stranger(client: TestClient) -> TestClient:
    """The app with accounts that recognise no session (no database needed)."""
    assert isinstance(client.app, FastAPI)
    client.app.dependency_overrides[get_accounts] = NoOneSignedIn
    return client


def test_the_key_is_compared_in_constant_time(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    compared: list[tuple[bytes, bytes]] = []
    constant_time = hmac.compare_digest

    def spy(given: bytes, expected: bytes) -> bool:
        compared.append((given, expected))
        return constant_time(given, expected)

    monkeypatch.setattr(hmac, "compare_digest", spy)  # auth.py looks it up on each call
    assert client.delete(f"/api/v1/songs/{SONG}", headers={"X-API-Key": WRONG_KEY}).status_code == 401
    assert compared == [(WRONG_KEY.encode(), API_KEY.encode())]


@pytest.mark.parametrize("sent", [None, WRONG_KEY, API_KEY])
def test_the_key_never_reaches_the_logs_or_a_response(
    client: TestClient, caplog: pytest.LogCaptureFixture, sent: str | None
) -> None:
    headers = {"X-API-Key": sent} if sent is not None else {}
    caplog.set_level(logging.DEBUG)
    responses = [
        client.delete(f"/api/v1/songs/{SONG}", headers=headers),  # 401, or 404 for a song that is not there
        client.put(f"/api/v1/songs/{SONG}/lyric-offset", headers=headers, json={"offset": "nonsense"}),  # 401 or 422
        client.get("/api/v1/debug/pitch-traces/not-a-trace", headers=headers),
    ]
    assert {r.status_code for r in responses} <= {401, 404, 422, 503}
    for response in responses:
        assert API_KEY not in response.text
        assert WRONG_KEY not in response.text
        assert API_KEY not in str(response.headers)
    assert API_KEY not in caplog.text
    assert WRONG_KEY not in caplog.text


# Destructive or private routes and the protection each must have. Each is called with no key and no session.
KEY_ROUTES = [
    ("POST", "/api/v1/songs"),
    ("DELETE", f"/api/v1/songs/{SONG}"),
    ("POST", f"/api/v1/songs/{SONG}/reprocess"),
    ("POST", "/api/v1/reprocess"),
    ("PUT", f"/api/v1/songs/{SONG}/stems/active"),
    ("PUT", f"/api/v1/songs/{SONG}/melody"),
    ("DELETE", f"/api/v1/songs/{SONG}/melody"),
    ("PUT", f"/api/v1/songs/{SONG}/lyric-offset"),
    ("DELETE", f"/api/v1/songs/{SONG}/align-lyrics"),
    ("DELETE", f"/api/v1/songs/{SONG}/lrclib-words"),
    ("POST", "/api/v1/lyrics/backfill"),
    ("GET", "/api/v1/debug/pitch-traces"),
    ("GET", "/api/v1/debug/pitch-traces/abc"),
    ("DELETE", "/api/v1/debug/pitch-traces/abc"),
]
SESSION_ROUTES = [
    ("POST", "/api/v1/ratings"),
    ("GET", "/api/v1/ratings"),
    ("POST", "/api/v1/debug/pitch-traces"),
    ("POST", f"/api/v1/recordings?song_id={SONG}"),
    ("GET", "/api/v1/me/recordings"),
    ("GET", "/api/v1/recordings/abc"),
    ("DELETE", "/api/v1/recordings/abc"),
    ("POST", "/api/v1/performances"),
    ("POST", "/api/v1/me/claim"),
    ("GET", "/api/v1/me/performances"),
]


@pytest.mark.parametrize(("method", "path"), KEY_ROUTES)
def test_key_routes_refuse_a_request_without_the_key(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path).status_code == 401
    assert client.request(method, path, headers={"X-API-Key": WRONG_KEY}).status_code == 401


@pytest.mark.parametrize(("method", "path"), SESSION_ROUTES)
def test_session_routes_refuse_a_request_without_a_session(stranger: TestClient, method: str, path: str) -> None:
    assert stranger.request(method, path).status_code == 401
    # the API key is not a session: it opens no player's routes
    assert stranger.request(method, path, headers={"X-API-Key": API_KEY}).status_code == 401

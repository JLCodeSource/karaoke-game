"""Who may call each of karaoke_app's routes (karaoke-security-api-auth; docs/security/api-auth.md).

* the API key is compared in constant time and never reaches the logs or an error body
* every destructive route refuses a request that has neither the API key nor a signed-in player's session
"""

import hmac
import logging

import pytest
from conftest import API_KEY
from fakes import FakeStorage
from fastapi import APIRouter, FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute, APIWebSocketRoute
from fastapi.testclient import TestClient

import main
from auth import admin_only, host_only, host_or_key, require_api_key
from deps import get_pitch_traces, get_recordings
from pitch_traces import PitchTraceStore
from players import PlayerInfo
from players_routes import get_accounts, same_origin, signed_in_account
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
    assert client.post("/api/v1/reprocess", headers={"X-API-Key": WRONG_KEY}).status_code == 401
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
# The scripts' routes: the batch runner (ingest, reprocess, choosing stems) and the MCP server (import, the phone
# rooms). The API key opens these, and so does a host's session.
KEY_ROUTES = [
    ("POST", "/api/v1/songs"),
    ("POST", f"/api/v1/songs/{SONG}/reprocess"),
    ("POST", "/api/v1/reprocess"),
    ("PUT", f"/api/v1/songs/{SONG}/stems/active"),
    ("POST", "/api/v1/music/import"),
    ("POST", "/api/v1/music/files/import"),
    ("GET", "/api/v1/phone/rooms"),
]
# Every other managing route: a host's session only. The API key does not open them.
HOST_ROUTES = [
    ("DELETE", f"/api/v1/songs/{SONG}"),
    ("GET", f"/api/v1/songs/{SONG}/ultrastar"),
    ("PUT", f"/api/v1/songs/{SONG}/melody"),
    ("DELETE", f"/api/v1/songs/{SONG}/melody"),
    ("PUT", f"/api/v1/songs/{SONG}/lyric-lines"),
    ("DELETE", f"/api/v1/songs/{SONG}/lyric-lines"),
    ("PUT", f"/api/v1/songs/{SONG}/lyric-offset"),
    ("POST", f"/api/v1/songs/{SONG}/align-lyrics"),
    ("DELETE", f"/api/v1/songs/{SONG}/align-lyrics"),
    ("POST", f"/api/v1/songs/{SONG}/lrclib-words"),
    ("DELETE", f"/api/v1/songs/{SONG}/lrclib-words"),
    ("POST", f"/api/v1/songs/{SONG}/lyrics"),
    ("POST", "/api/v1/lyrics/backfill"),
    ("GET", "/api/v1/lyrics/backfill/abc"),
    ("POST", "/api/v1/covers/backfill"),
    ("GET", "/api/v1/covers/backfill/abc"),
    ("GET", "/api/v1/debug/pitch-traces"),
    ("GET", "/api/v1/debug/pitch-traces/abc"),
    ("DELETE", "/api/v1/debug/pitch-traces/abc"),
    ("GET", "/api/v1/hosts"),
    ("POST", "/api/v1/hosts"),
    ("DELETE", f"/api/v1/hosts/{SONG}"),
    ("GET", "/api/v1/host-actions"),
    ("GET", "/api/v1/music/browse"),
    ("POST", "/api/v1/music/folders"),
    ("DELETE", "/api/v1/music/folders/1"),
    ("POST", "/api/v1/music/scan"),
    ("GET", "/api/v1/music/scan/abc"),
    ("POST", "/api/v1/music/lookup"),
    ("GET", "/api/v1/music/files/1/names"),
    ("POST", "/api/v1/music/files/1/name"),
    ("POST", "/api/v1/music/files/1/name/undo"),
    ("POST", "/api/v1/find-missing"),
    ("POST", "/api/v1/find-missing/cancel"),
    ("POST", "/api/v1/find-missing/resume"),
]
# The Admin page's routes: an administrator's second-factor session only (not a host's, not the API key).
ADMIN_ROUTES = [
    ("GET", "/api/v1/admin/players"),
    ("POST", f"/api/v1/admin/players/{SONG}/approve"),
    ("POST", f"/api/v1/admin/players/{SONG}/refuse"),
    ("POST", f"/api/v1/admin/players/{SONG}/disable"),
    ("POST", f"/api/v1/admin/players/{SONG}/enable"),
    ("POST", f"/api/v1/admin/players/{SONG}/host"),
    ("DELETE", f"/api/v1/admin/players/{SONG}/host"),
    ("DELETE", f"/api/v1/admin/players/{SONG}/admin"),
    ("DELETE", f"/api/v1/admin/players/{SONG}/second-factor"),
    ("DELETE", f"/api/v1/admin/players/{SONG}"),
    ("POST", f"/api/v1/admin/players/{SONG}/password"),
    ("GET", "/api/v1/admin/settings"),
    ("PUT", "/api/v1/admin/settings/acoustid-key"),
    ("DELETE", "/api/v1/admin/settings/acoustid-key"),
    ("PUT", "/api/v1/admin/settings/renaming"),
]
SESSION_ROUTES = [
    ("POST", "/api/v1/ratings"),
    ("POST", "/api/v1/me/password"),
    ("GET", "/api/v1/ratings"),
    ("POST", "/api/v1/debug/pitch-traces"),
    ("POST", f"/api/v1/recordings?song_id={SONG}"),
    ("GET", "/api/v1/me/recordings"),
    ("GET", "/api/v1/recordings/abc"),
    ("DELETE", "/api/v1/recordings/abc"),
    ("POST", "/api/v1/recordings/abc/shares"),
    ("GET", "/api/v1/recordings/abc/shares"),
    ("DELETE", "/api/v1/shares/abc"),
    ("POST", "/api/v1/performances"),
    ("POST", "/api/v1/me/claim"),
    ("GET", "/api/v1/me/performances"),
    ("DELETE", "/api/v1/me/performances"),
    ("DELETE", "/api/v1/me/performances/abc"),
    ("DELETE", "/api/v1/me/recordings"),
    ("GET", "/api/v1/me/pitch-traces"),
    ("GET", "/api/v1/me/pitch-traces/abc"),
    ("DELETE", "/api/v1/me/pitch-traces"),
    ("DELETE", "/api/v1/me/pitch-traces/abc"),
]


@pytest.mark.parametrize(("method", "path"), KEY_ROUTES)
def test_key_routes_refuse_a_request_without_the_key(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path).status_code == 401
    assert client.request(method, path, headers={"X-API-Key": WRONG_KEY}).status_code == 401


@pytest.mark.parametrize(("method", "path"), HOST_ROUTES)
def test_host_routes_refuse_the_api_key(client: TestClient, method: str, path: str) -> None:
    """Only the scripts' routes take the key (karaoke-security-api-key-scope): here it is no better than nothing."""
    assert client.request(method, path).status_code == 401
    assert client.request(method, path, headers={"X-API-Key": API_KEY}).status_code == 401


@pytest.mark.parametrize(("method", "path"), ADMIN_ROUTES)
def test_admin_routes_refuse_the_api_key_and_a_stranger(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path).status_code == 401
    assert client.request(method, path, headers={"X-API-Key": API_KEY}).status_code == 401


@pytest.mark.parametrize(("method", "path"), SESSION_ROUTES)
def test_session_routes_refuse_a_request_without_a_session(stranger: TestClient, method: str, path: str) -> None:
    assert stranger.request(method, path).status_code == 401
    # the API key is not a session: it opens no player's routes
    assert stranger.request(method, path, headers={"X-API-Key": API_KEY}).status_code == 401


# Every route and the protection its dependencies give it (docs/security/api-auth.md says why each open one is open).
# "key": X-API-Key; "host-or-key": the key or a host's session (docs/security/hosts.md), for the scripts' routes only;
# "host": a host's session alone, for every other managing route; "session": a signed-in
# player's cookie; "same-origin": refused when sent from another site's page.
INVENTORY = {
    ("GET", "/health"): "open",
    ("GET", "/metrics"): "open",
    ("GET", "/status"): "open",
    ("GET", "/ready"): "open",
    ("POST", "/api/v1/songs"): "host-or-key+same-origin",
    ("POST", "/api/v1/songs/ultrastar"): "host-or-key+same-origin",
    ("GET", "/api/v1/songs/{song_id}/ultrastar"): "host+same-origin",  # rate-limited (RATE_LIMIT_EXPORTS)
    ("GET", "/api/v1/songs"): "open",
    ("GET", "/songs/{song_id}/status"): "open",
    ("GET", "/songs/{song_id}"): "open",
    ("GET", "/songs/{song_id}/lyric-notes"): "open",
    ("POST", "/api/v1/songs/{song_id}/align-lyrics"): "host+same-origin",
    ("DELETE", "/api/v1/songs/{song_id}/align-lyrics"): "host+same-origin",
    ("POST", "/api/v1/songs/{song_id}/lrclib-words"): "host+same-origin",
    ("POST", "/api/v1/lyrics/backfill"): "host+same-origin",
    ("GET", "/api/v1/lyrics/backfill/{job_id}"): "host+same-origin",
    ("POST", "/api/v1/covers/backfill"): "host+same-origin",
    ("GET", "/api/v1/covers/backfill/{job_id}"): "host+same-origin",
    ("POST", "/api/v1/songs/{song_id}/lyrics"): "host+same-origin",
    ("DELETE", "/api/v1/songs/{song_id}/lrclib-words"): "host+same-origin",
    ("PUT", "/api/v1/songs/{song_id}/lyric-offset"): "host+same-origin",
    ("GET", "/api/v1/songs/{song_id}/melody"): "open",
    ("PUT", "/api/v1/songs/{song_id}/melody"): "host+same-origin",
    ("DELETE", "/api/v1/songs/{song_id}/melody"): "host+same-origin",
    ("GET", "/api/v1/songs/{song_id}/lyric-lines"): "open",
    ("PUT", "/api/v1/songs/{song_id}/lyric-lines"): "host+same-origin",
    ("DELETE", "/api/v1/songs/{song_id}/lyric-lines"): "host+same-origin",
    ("GET", "/data/lyrics/{song_id}"): "open",
    ("GET", "/data/melody/{song_id}"): "open",
    ("GET", "/data/accompaniment/{song_id}"): "open",
    ("GET", "/data/vocals/{song_id}"): "open",
    ("GET", "/data/stems/{song_id}/{option}/{stem}"): "open",
    ("GET", "/api/v1/songs/{song_id}/stems"): "open",
    ("PUT", "/api/v1/songs/{song_id}/stems/active"): "host-or-key+same-origin",
    ("POST", "/api/v1/songs/{song_id}/reprocess"): "host-or-key+same-origin",
    ("POST", "/api/v1/reprocess"): "host-or-key+same-origin",
    ("DELETE", "/api/v1/songs/{song_id}"): "host+same-origin",
    ("GET", "/api/v1/find-missing"): "open",  # counts only, so every device can follow the job
    ("POST", "/api/v1/find-missing"): "host+same-origin",
    ("POST", "/api/v1/find-missing/cancel"): "host+same-origin",
    ("POST", "/api/v1/find-missing/resume"): "host+same-origin",
    ("GET", "/api/v1/music"): "open",
    ("GET", "/api/v1/music/art"): "open",
    ("POST", "/api/v1/music/enrich"): "same-origin",
    ("GET", "/api/v1/music/found-art"): "open",
    ("POST", "/api/v1/music/import"): "host-or-key+same-origin",
    ("GET", "/api/v1/first-run"): "open",
    ("GET", "/api/v1/music/folders"): "open",
    ("POST", "/api/v1/music/folders"): "host+same-origin",
    ("DELETE", "/api/v1/music/folders/{folder_id}"): "host+same-origin",
    ("GET", "/api/v1/music/browse"): "host+same-origin",
    ("POST", "/api/v1/music/scan"): "host+same-origin",
    ("GET", "/api/v1/music/scan/{job_id}"): "host+same-origin",
    ("POST", "/api/v1/music/lookup"): "host+same-origin",
    ("GET", "/api/v1/music/files"): "open",
    ("GET", "/api/v1/music/files/{file_id}/names"): "host+same-origin",
    ("POST", "/api/v1/music/files/{file_id}/name"): "host+same-origin",
    ("POST", "/api/v1/music/files/{file_id}/name/undo"): "host+same-origin",
    ("POST", "/api/v1/music/files/import"): "host-or-key+same-origin",
    ("GET", "/api/v1/songs/{song_id}/cover"): "open",
    ("POST", "/api/v1/me/passkeys/options"): "session+same-origin",
    ("POST", "/api/v1/me/passkeys"): "session+same-origin",
    ("GET", "/api/v1/me/passkeys"): "session",
    ("POST", "/api/v1/me/passkeys/{row_id}/remove"): "session+same-origin",
    ("POST", "/api/v1/passkeys/options"): "same-origin",
    ("POST", "/api/v1/passkeys/sign-in"): "same-origin",
    ("POST", "/api/v1/performances"): "session+same-origin",
    ("POST", "/api/v1/guest-performances"): "same-origin",
    ("POST", "/api/v1/queue/{entry_id}/result"): "same-origin",  # open; only a host's TV reaches accounts; see the route
    ("POST", "/api/v1/queue/{entry_id}/recording"): "host+same-origin",  # a host's TV; kept for the turn's account
    ("POST", "/api/v1/me/claim"): "session+same-origin",
    ("GET", "/api/v1/songs/{song_id}/leaderboard"): "open",
    ("GET", "/api/v1/scoreboard/night"): "open",  # the TV is not signed in: it shows the room the night's scores
    ("GET", "/api/v1/me/performances"): "session",
    ("DELETE", "/api/v1/me/performances"): "session+same-origin",
    ("DELETE", "/api/v1/me/performances/{performance_id}"): "session+same-origin",
    ("GET", "/api/v1/phone/remote"): "open",  # the TV is not signed in: it only learns the address phones use
    ("POST", "/api/v1/phone/rooms"): "open",  # karaoke-security-phone-rooms-websocket
    ("GET", "/api/v1/phone/rooms"): "host-or-key+same-origin",  # the open rooms, never their tokens (the MCP server)
    ("WS", "/api/v1/phone/rooms/{code}/ws"): "open",  # the room's token is checked in the handler
    ("POST", "/api/v1/phone/rooms/{code}/join-code"): "same-origin",  # and the room's player token, in the body
    ("POST", "/api/v1/debug/pitch-traces"): "session+same-origin",
    ("GET", "/api/v1/debug/pitch-traces"): "host+same-origin",
    ("GET", "/api/v1/debug/pitch-traces/{trace_id}"): "host+same-origin",
    ("DELETE", "/api/v1/debug/pitch-traces/{trace_id}"): "host+same-origin",
    ("GET", "/api/v1/me/pitch-traces"): "session",
    ("GET", "/api/v1/me/pitch-traces/{trace_id}"): "session",
    ("DELETE", "/api/v1/me/pitch-traces"): "session+same-origin",
    ("DELETE", "/api/v1/me/pitch-traces/{trace_id}"): "session+same-origin",
    ("POST", "/api/v1/players"): "same-origin",
    ("POST", "/api/v1/sessions"): "same-origin",
    ("DELETE", "/api/v1/sessions"): "same-origin",
    ("GET", "/api/v1/me"): "open",
    ("DELETE", "/api/v1/me"): "session+same-origin",
    ("POST", "/api/v1/me/delete/options"): "session+same-origin",
    ("POST", "/api/v1/me/delete/passkey"): "session+same-origin",
    ("GET", "/api/v1/hosts"): "host+same-origin",
    ("POST", "/api/v1/hosts"): "host+same-origin",
    ("DELETE", "/api/v1/hosts/{player_id}"): "host+same-origin",
    ("GET", "/api/v1/host-actions"): "host+same-origin",
    ("GET", "/api/v1/admin/players"): "admin+same-origin",
    ("POST", "/api/v1/admin/players/{player_id}/approve"): "admin+same-origin",
    ("POST", "/api/v1/admin/players/{player_id}/refuse"): "admin+same-origin",
    ("POST", "/api/v1/admin/players/{player_id}/disable"): "admin+same-origin",
    ("POST", "/api/v1/admin/players/{player_id}/enable"): "admin+same-origin",
    ("POST", "/api/v1/admin/players/{player_id}/host"): "admin+same-origin",
    ("DELETE", "/api/v1/admin/players/{player_id}/host"): "admin+same-origin",
    ("DELETE", "/api/v1/admin/players/{player_id}/admin"): "admin+same-origin",
    ("DELETE", "/api/v1/admin/players/{player_id}/second-factor"): "admin+same-origin",
    ("DELETE", "/api/v1/admin/players/{player_id}"): "admin+same-origin",
    ("POST", "/api/v1/admin/players/{player_id}/password"): "admin+same-origin",
    ("GET", "/api/v1/admin/settings"): "admin+same-origin",
    ("PUT", "/api/v1/admin/settings/acoustid-key"): "admin+same-origin",
    ("DELETE", "/api/v1/admin/settings/acoustid-key"): "admin+same-origin",
    ("PUT", "/api/v1/admin/settings/renaming"): "admin+same-origin",
    ("POST", "/api/v1/me/password"): "session+same-origin",
    ("GET", "/api/v1/me/totp"): "session",
    ("POST", "/api/v1/me/totp"): "session+same-origin",
    ("POST", "/api/v1/me/totp/confirm"): "session+same-origin",
    ("POST", "/api/v1/me/totp/remove"): "session+same-origin",
    ("GET", "/api/v1/queue"): "open",
    ("POST", "/api/v1/queue"): "same-origin",
    ("POST", "/api/v1/queue/next"): "same-origin",
    ("POST", "/api/v1/queue/{entry_id}/move"): "same-origin",
    ("DELETE", "/api/v1/queue/{entry_id}"): "same-origin",
    ("POST", "/api/v1/queue/{entry_id}/duet"): "same-origin",
    ("POST", "/api/v1/queue/{entry_id}/takeover"): "same-origin",
    ("POST", "/api/v1/queue/{entry_id}/takeover/answer"): "same-origin",  # and only the queuer's browser, or a host
    ("GET", "/api/v1/queue/events"): "open",
    ("PUT", "/api/v1/tv/remotes/{remote_id}"): "same-origin",  # a remote says it is connected (and still is)
    ("DELETE", "/api/v1/tv/remotes/{remote_id}"): "same-origin",  # a remote disconnects: the TV forgets it
    ("POST", "/api/v1/tv/mic"): "same-origin",  # a remote asks the TV to show a mic code; the route returns nothing
    ("GET", "/api/v1/tv/events"): "open",  # the TV learns how many remotes there are and when a mic code was asked for
    ("POST", "/api/v1/ratings"): "session+same-origin",
    ("GET", "/api/v1/ratings"): "session",
    ("POST", "/api/v1/recordings"): "session+same-origin",
    ("GET", "/api/v1/me/recordings"): "session",
    ("DELETE", "/api/v1/me/recordings"): "session+same-origin",
    ("GET", "/api/v1/recordings/{recording_id}"): "session",
    ("DELETE", "/api/v1/recordings/{recording_id}"): "session+same-origin",
    ("POST", "/api/v1/recordings/{recording_id}/shares"): "session+same-origin",
    ("GET", "/api/v1/recordings/{recording_id}/shares"): "session",
    ("DELETE", "/api/v1/shares/{share_id}"): "session+same-origin",
    ("GET", "/api/v1/shared/{token}"): "open",  # the token is the key; rate-limited (docs/security/recording-share-links.md)
    ("GET", "/api/v1/shared/{token}/media"): "open",  # likewise
}
GUARDS = (
    (require_api_key, "key"),
    (host_or_key, "host-or-key"),
    (host_only, "host"),
    (admin_only, "admin"),
    (signed_in_account, "session"),  # current_player builds on it and also refuses a waiting account
    (same_origin, "same-origin"),
)


def _calls(dependant: Dependant) -> set[object]:
    found: set[object] = set()
    for sub in dependant.dependencies:
        found |= {sub.call} | _calls(sub)
    return found


def protections() -> dict[tuple[str, str], str]:
    """What guards each route of the app: its own routes and those of every router main includes."""
    routers = [router for router in vars(main).values() if isinstance(router, APIRouter)]
    routes = [*main.app.routes, *(route for router in routers for route in router.routes)]
    found: dict[tuple[str, str], str] = {}
    for route in routes:
        if not isinstance(route, APIRoute | APIWebSocketRoute):
            continue  # the docs pages, the included routers themselves and the static player
        calls = _calls(route.dependant)
        protection = "+".join(name for guard, name in GUARDS if guard in calls) or "open"
        for method in getattr(route, "methods", None) or ["WS"]:
            found[(method, route.path)] = protection
    return found


def test_every_route_has_the_protection_the_inventory_says() -> None:
    assert protections() == INVENTORY


def test_the_inventory_covers_every_http_route_the_app_serves() -> None:
    schema = main.app.openapi()["paths"]
    served = {(method.upper(), path) for path, ops in schema.items() for method in ops}
    assert served == {route for route in INVENTORY if route[0] != "WS"}


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "/api/v1/queue", {"song_id": SONG}),
        ("POST", "/api/v1/queue/next", None),
        ("POST", "/api/v1/queue/abc/move", {"by": 1}),
        ("DELETE", "/api/v1/queue/abc", None),
        ("POST", "/api/v1/queue/abc/duet", {"name": "Bob"}),
        ("POST", "/api/v1/queue/abc/takeover", {"name": "Bob"}),
        ("POST", "/api/v1/queue/abc/takeover/answer", {"accept": True}),
    ],
)
def test_another_sites_page_cannot_change_the_queue(
    client: TestClient, method: str, path: str, body: dict[str, object] | None
) -> None:
    response = client.request(method, path, json=body, headers={"Origin": "http://evil.example"})
    assert response.status_code == 403
    # from the game's own page the request reaches the queue (503 here: these tests have no database)
    own = client.request(method, path, json=body, headers={"Origin": "http://testserver"})
    assert own.status_code == 503

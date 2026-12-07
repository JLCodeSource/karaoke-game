"""The open write routes are limited per client address (karaoke-security-open-write-rate-limits).

These tests have no database, so a request that gets past the limiter ends in 503 (or 201 for phone rooms); the limiter's own
answer is 429 with Retry-After. The addresses are what uvicorn resolved from Caddy's X-Forwarded-For (address_key).
"""

from collections.abc import Callable, Iterator

import httpx2
import pytest
from fakes import FakeStorage
from fastapi.testclient import TestClient

from deps import get_recordings, get_shares
from main import app
from recordings import RecordingStore
from settings import get_settings
from shares import ShareStore

OWN = {"Origin": "http://testserver"}
EVIL = {"Origin": "http://evil.example"}
Send = Callable[[TestClient], httpx2.Response]


@pytest.fixture(autouse=True)
def _no_database(monkeypatch: pytest.MonkeyPatch) -> None:
    """Earlier tests' lifespans leave a queue and scores store on the shared app; these tests want none."""
    monkeypatch.setattr(app.state, "queue", None, raising=False)
    monkeypatch.setattr(app.state, "performances", None, raising=False)
    monkeypatch.setattr(app.state, "accounts", None, raising=False)


@pytest.fixture(autouse=True)
def _in_memory_shares() -> Iterator[None]:
    """The share-link routes read in-memory stores (these tests run no MinIO)."""
    storage = FakeStorage()
    app.dependency_overrides[get_shares] = lambda: ShareStore(storage, "recordings")
    app.dependency_overrides[get_recordings] = lambda: RecordingStore(storage, "recordings", 1024)
    yield
    app.dependency_overrides.pop(get_shares, None)
    app.dependency_overrides.pop(get_recordings, None)


def _from(address: str) -> TestClient:
    return TestClient(app, client=(address, 50000))


def _add_song(client: TestClient) -> httpx2.Response:
    return client.post("/api/v1/queue", json={"song_id": "a" * 36}, headers=OWN)


def _next(client: TestClient) -> httpx2.Response:
    return client.post("/api/v1/queue/next", headers=OWN)


def _move(client: TestClient) -> httpx2.Response:
    return client.post("/api/v1/queue/abc/move", json={"by": 1}, headers=OWN)


def _remove(client: TestClient) -> httpx2.Response:
    return client.delete("/api/v1/queue/abc", headers=OWN)


def test_the_default_limits_are_generous_but_finite() -> None:
    settings = get_settings()
    assert settings.rate_limit_window_seconds == 60
    assert settings.rate_limit_queue == 120
    assert settings.rate_limit_guest_scores == 30
    assert settings.rate_limit_phone_rooms == 60
    assert settings.rate_limit_sign_up == 10
    assert settings.rate_limit_shared_views == 300  # a video plays as many Range requests


def test_the_limits_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RATE_LIMIT_WINDOW_SECONDS", "10")
    monkeypatch.setenv("RATE_LIMIT_QUEUE", "7")
    monkeypatch.setenv("RATE_LIMIT_GUEST_SCORES", "8")
    monkeypatch.setenv("RATE_LIMIT_PHONE_ROOMS", "9")
    monkeypatch.setenv("RATE_LIMIT_SIGN_UP", "4")
    monkeypatch.setenv("RATE_LIMIT_SHARED_VIEWS", "5")
    settings = get_settings()
    assert (settings.rate_limit_window_seconds, settings.rate_limit_queue) == (10, 7)
    assert (settings.rate_limit_guest_scores, settings.rate_limit_phone_rooms) == (8, 9)
    assert settings.rate_limit_sign_up == 4
    assert settings.rate_limit_shared_views == 5


@pytest.mark.parametrize("send", [_add_song, _next, _move, _remove])
def test_queue_changes_are_refused_over_the_limit(monkeypatch: pytest.MonkeyPatch, send: Send) -> None:
    monkeypatch.setenv("RATE_LIMIT_QUEUE", "3")
    client = _from("198.51.100.1")
    assert [send(client).status_code for _ in range(3)] == [503, 503, 503]
    over = send(client)
    assert over.status_code == 429
    assert int(over.headers["Retry-After"]) >= 1


def test_the_four_queue_changes_share_one_allowance(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RATE_LIMIT_QUEUE", "3")
    client = _from("198.51.100.1")
    assert [send(client).status_code for send in (_add_song, _next, _move)] == [503, 503, 503]
    assert _remove(client).status_code == 429


def test_requests_from_other_sites_do_not_use_up_the_allowance(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RATE_LIMIT_QUEUE", "2")
    client = _from("198.51.100.1")
    for _ in range(5):
        assert client.post("/api/v1/queue", json={"song_id": "a" * 36}, headers=EVIL).status_code == 403
    assert _add_song(client).status_code == 503


def test_reading_the_queue_is_not_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RATE_LIMIT_QUEUE", "1")
    client = _from("198.51.100.1")
    assert [client.get("/api/v1/queue").status_code for _ in range(5)] == [503] * 5


GUEST_SCORE = {"name": "Ann", "song_id": "3f2b8c1e-5d4a-4e6b-9a7c-1d2e3f4a5b6c", "score": 80}


def _guest_score(client: TestClient, headers: dict[str, str] = OWN) -> httpx2.Response:
    return client.post("/api/v1/guest-performances", json=GUEST_SCORE, headers=headers)


def test_guest_scores_and_queue_changes_have_separate_allowances(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RATE_LIMIT_GUEST_SCORES", "1")
    client = _from("198.51.100.1")
    _guest_score(client)
    assert _add_song(client).status_code == 503


def test_cross_site_guest_scores_do_not_use_up_the_allowance(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RATE_LIMIT_GUEST_SCORES", "1")
    client = _from("198.51.100.1")
    assert _guest_score(client, EVIL).status_code == 403
    assert _guest_score(client).status_code == 503


def _open_room(client: TestClient) -> httpx2.Response:
    return client.post("/api/v1/phone/rooms")


def _sign_up(client: TestClient, headers: dict[str, str] = OWN) -> httpx2.Response:
    return client.post("/api/v1/players", json={"name": "Ann", "password": "not-a-real-password"}, headers=headers)


def test_cross_site_sign_ups_do_not_use_up_the_allowance(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RATE_LIMIT_SIGN_UP", "1")
    client = _from("198.51.100.1")
    assert _sign_up(client, EVIL).status_code == 403
    assert _sign_up(client).status_code == 503


def _view_share(client: TestClient) -> httpx2.Response:
    return client.get("/api/v1/shared/no-such-link")  # malformed: refused before any storage is asked


def _play_share(client: TestClient) -> httpx2.Response:
    return client.get("/api/v1/shared/no-such-link/media")


def test_viewing_and_playing_a_shared_link_share_one_allowance(monkeypatch: pytest.MonkeyPatch) -> None:
    """A guesser cannot double their tries by alternating the two routes."""
    monkeypatch.setenv("RATE_LIMIT_SHARED_VIEWS", "2")
    client = _from("198.51.100.1")
    assert [_view_share(client).status_code, _play_share(client).status_code] == [404, 404]
    assert _view_share(client).status_code == 429
    assert _play_share(client).status_code == 429


# (the limit's variable, a request on its route, what the route answers when it is let through)
OPEN_ROUTES = [
    pytest.param("RATE_LIMIT_QUEUE", _add_song, 503, id="queue"),
    pytest.param("RATE_LIMIT_GUEST_SCORES", _guest_score, 503, id="guest-scores"),
    pytest.param("RATE_LIMIT_PHONE_ROOMS", _open_room, 201, id="phone-rooms"),
    pytest.param("RATE_LIMIT_SIGN_UP", _sign_up, 503, id="sign-up"),
    pytest.param("RATE_LIMIT_SHARED_VIEWS", _view_share, 404, id="shared-view"),
    pytest.param("RATE_LIMIT_SHARED_VIEWS", _play_share, 404, id="shared-media"),
]


@pytest.mark.parametrize(("variable", "send", "passed"), OPEN_ROUTES)
def test_just_under_the_limit_passes_and_one_over_is_refused(
    monkeypatch: pytest.MonkeyPatch, variable: str, send: Send, passed: int
) -> None:
    monkeypatch.setenv(variable, "3")
    client = _from("198.51.100.1")
    assert [send(client).status_code for _ in range(3)] == [passed] * 3
    over = send(client)
    assert over.status_code == 429
    assert int(over.headers["Retry-After"]) >= 1


@pytest.mark.parametrize(("variable", "send", "passed"), OPEN_ROUTES)
def test_two_addresses_are_limited_separately(monkeypatch: pytest.MonkeyPatch, variable: str, send: Send, passed: int) -> None:
    monkeypatch.setenv(variable, "1")
    first, second = _from("198.51.100.1"), _from("198.51.100.2")
    send(first)
    assert send(first).status_code == 429
    assert send(second).status_code == passed

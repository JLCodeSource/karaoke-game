"""The open write routes are limited per client address (karaoke-security-open-write-rate-limits).

These tests have no database, so a request that gets past the limiter ends in 503 (or 201 for phone rooms); the limiter's own
answer is 429 with Retry-After. The addresses are what uvicorn resolved from Caddy's X-Forwarded-For (address_key).
"""

from collections.abc import Callable

import httpx2
import pytest
from fastapi.testclient import TestClient

from main import app
from settings import get_settings

OWN = {"Origin": "http://testserver"}
EVIL = {"Origin": "http://evil.example"}
Send = Callable[[TestClient], httpx2.Response]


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


def test_the_limits_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RATE_LIMIT_WINDOW_SECONDS", "10")
    monkeypatch.setenv("RATE_LIMIT_QUEUE", "7")
    monkeypatch.setenv("RATE_LIMIT_GUEST_SCORES", "8")
    monkeypatch.setenv("RATE_LIMIT_PHONE_ROOMS", "9")
    settings = get_settings()
    assert (settings.rate_limit_window_seconds, settings.rate_limit_queue) == (10, 7)
    assert (settings.rate_limit_guest_scores, settings.rate_limit_phone_rooms) == (8, 9)


@pytest.mark.parametrize("send", [_add_song, _next, _move, _remove])
def test_queue_changes_are_refused_over_the_limit(monkeypatch: pytest.MonkeyPatch, send: Send) -> None:
    monkeypatch.setenv("RATE_LIMIT_QUEUE", "3")
    client = _from("10.0.0.1")
    assert [send(client).status_code for _ in range(3)] == [503, 503, 503]
    over = send(client)
    assert over.status_code == 429
    assert int(over.headers["Retry-After"]) >= 1


def test_the_four_queue_changes_share_one_allowance(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RATE_LIMIT_QUEUE", "3")
    client = _from("10.0.0.1")
    assert [send(client).status_code for send in (_add_song, _next, _move)] == [503, 503, 503]
    assert _remove(client).status_code == 429


def test_two_addresses_have_separate_queue_allowances(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RATE_LIMIT_QUEUE", "2")
    first, second = _from("10.0.0.1"), _from("10.0.0.2")
    for _ in range(2):
        _add_song(first)
    assert _add_song(first).status_code == 429
    assert _add_song(second).status_code == 503


def test_requests_from_other_sites_do_not_use_up_the_allowance(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RATE_LIMIT_QUEUE", "2")
    client = _from("10.0.0.1")
    for _ in range(5):
        assert client.post("/api/v1/queue", json={"song_id": "a" * 36}, headers=EVIL).status_code == 403
    assert _add_song(client).status_code == 503


def test_reading_the_queue_is_not_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RATE_LIMIT_QUEUE", "1")
    client = _from("10.0.0.1")
    assert [client.get("/api/v1/queue").status_code for _ in range(5)] == [503] * 5

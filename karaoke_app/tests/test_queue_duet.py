"""Joining the turn being sung as a duet, from another phone, for a short while after it starts."""

import uuid

import pytest
from fastapi.testclient import TestClient
from test_queue_api import _song, api, browser  # noqa: F401 - `api` is the fixture

import singing_queue


def _sing(client: TestClient, database_url: str, singers: list[str]) -> str:
    """Queue a turn for ``singers`` and start it; its id."""
    song = _song(database_url, "Paper Lanterns")
    entry = str(client.post("/api/v1/queue", json={"song_id": song, "singers": singers}).json()["entry_id"])
    client.post("/api/v1/queue/next")
    return entry


def _join(client: TestClient, entry: str, name: str) -> int:
    return client.post(f"/api/v1/queue/{entry}/duet", json={"name": name}).status_code


def test_another_phone_joins_the_turn_being_sung(api: TestClient, database_url: str) -> None:  # noqa: F811
    entry = _sing(api, database_url, ["Ann"])
    with browser(api, {}) as other:
        assert 0 < other.get("/api/v1/queue").json()["turns"][0]["duet_seconds"] <= singing_queue.OFFER_SECONDS
        response = other.post(f"/api/v1/queue/{entry}/duet", json={"name": " Bob "})
        assert response.status_code == 200
        assert response.json()["singers"] == ["Ann", "Bob"]
        assert response.json()["duet_seconds"] is None  # both places are taken
        assert _join(other, entry, "Cat") == 409
    assert api.get("/api/v1/queue").json()["turns"][0]["singers"] == ["Ann", "Bob"]


def test_a_signed_in_singer_joins_under_their_own_name(api: TestClient, database_url: str) -> None:  # noqa: F811
    entry = _sing(api, database_url, ["Ann"])
    with browser(api, {}) as other:
        assert other.post("/api/v1/players", json={"name": "Dee", "password": "a long pass phrase"}).status_code == 201
        assert other.post(f"/api/v1/queue/{entry}/duet", json={"name": "Someone"}).json()["singers"] == ["Ann", "Dee"]


def test_who_cannot_join(api: TestClient, database_url: str, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    assert _join(api, str(uuid.uuid4()), "Bob") == 404
    assert _join(api, "not-a-uuid", "Bob") == 404
    entry = _sing(api, database_url, ["Ann"])
    assert _join(api, entry, "  ") == 422
    assert _join(api, entry, "ann") == 409  # already singing it
    waiting = api.post("/api/v1/queue", json={"song_id": _song(database_url, "Tin Kite"), "singers": ["Ann"]}).json()
    assert waiting["duet_seconds"] is None
    assert _join(api, waiting["entry_id"], "Bob") == 409  # not being sung yet
    monkeypatch.setattr(singing_queue, "OFFER_SECONDS", 0)
    assert api.get("/api/v1/queue").json()["turns"][0]["duet_seconds"] is None
    assert _join(api, entry, "Bob") == 409  # too late


def test_a_turn_open_to_anyone_has_no_duet_to_join(api: TestClient, database_url: str) -> None:  # noqa: F811
    entry = _sing(api, database_url, [])
    assert _join(api, entry, "Bob") == 409

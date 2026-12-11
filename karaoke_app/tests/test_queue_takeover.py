"""Taking over the turn being sung: another phone asks, and the phone that queued it agrees or not."""

import uuid

import pytest
from fastapi.testclient import TestClient
from test_queue_api import _song, api, browser  # noqa: F401 - `api` is the fixture
from test_queue_duet import _sing

import singing_queue


def _ask(client: TestClient, entry: str, name: str) -> int:
    return client.post(f"/api/v1/queue/{entry}/takeover", json={"name": name}).status_code


def _answer(client: TestClient, entry: str, *, accept: bool) -> int:
    return client.post(f"/api/v1/queue/{entry}/takeover/answer", json={"accept": accept}).status_code


def _now(client: TestClient) -> dict[str, object]:
    turn: dict[str, object] = client.get("/api/v1/queue").json()["turns"][0]
    return turn


def test_the_queuer_agrees_and_the_turn_is_the_new_singers(api: TestClient, database_url: str) -> None:  # noqa: F811
    entry = _sing(api, database_url, ["Ann"])
    bobs: dict[str, str] = {}
    with browser(api, bobs) as bob:
        assert _now(bob)["takeover_seconds"]
        assert _ask(bob, entry, "Bob") == 202
        assert _now(bob)["takeover_by"] is None  # only the queuer is asked
        assert _answer(bob, entry, accept=True) == 403
        assert _ask(bob, entry, "Cat") == 409  # one question at a time
    assert (_now(api)["takeover_by"], _now(api)["singers"]) == ("Bob", ["Ann"])
    assert _answer(api, entry, accept=True) == 204
    assert (_now(api)["takeover_by"], _now(api)["singers"], _now(api)["mine"]) == (None, ["Bob"], False)
    with browser(api, bobs) as bob:
        assert _now(bob)["mine"] is True  # theirs to remove now


def test_the_queuer_says_no(api: TestClient, database_url: str) -> None:  # noqa: F811
    entry = _sing(api, database_url, ["Ann"])
    with browser(api, {}) as bob:
        assert _ask(bob, entry, "Bob") == 202
    assert _answer(api, entry, accept=False) == 204
    assert (_now(api)["takeover_by"], _now(api)["singers"]) == (None, ["Ann"])
    assert _answer(api, entry, accept=True) == 409  # nothing left to answer


def test_who_cannot_ask(api: TestClient, database_url: str, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    assert _ask(api, str(uuid.uuid4()), "Bob") == 404
    entry = _sing(api, database_url, ["Ann"])
    assert _ask(api, entry, "Bob") == 409  # the queuer's own phone
    with browser(api, {}) as bob:
        assert _ask(bob, entry, "  ") == 422
        assert _ask(bob, entry, "ann") == 409  # already singing it
        monkeypatch.setattr(singing_queue, "OFFER_SECONDS", 0)
        assert _now(bob)["takeover_seconds"] is None
        assert _ask(bob, entry, "Bob") == 409  # too late

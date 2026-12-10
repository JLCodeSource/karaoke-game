"""The TV desk: remotes announce themselves, a mic code is asked for, and the TV hears of both (real app, no database)."""

import asyncio
import json
import time

import pytest
from fastapi.testclient import TestClient

from tv_desk import TvDesk, tv_events

OWN = {"Origin": "http://testserver"}
OTHER = {"Origin": "http://evil.example"}


def test_a_desk_with_no_remotes_has_none_and_no_mic_request() -> None:
    assert TvDesk().state(0) == {"remotes": 0, "mic": 0}


def test_a_remote_that_beats_is_counted_once_however_often_it_beats() -> None:
    desk = TvDesk()
    desk.beat("remote-one", 0)
    desk.beat("remote-one", 5)
    desk.beat("remote-two", 5)
    assert desk.state(6)["remotes"] == 2


def test_a_remote_that_stops_beating_is_forgotten_after_the_ttl() -> None:
    desk = TvDesk(ttl=45)
    desk.beat("remote-one", 0)
    assert desk.state(44)["remotes"] == 1
    assert desk.state(46)["remotes"] == 0


def test_a_remote_that_leaves_is_forgotten_at_once() -> None:
    desk = TvDesk()
    desk.beat("remote-one", 0)
    desk.leave("remote-one")
    desk.leave("never-seen")  # nothing to forget is fine
    assert desk.state(1)["remotes"] == 0


def test_each_ask_for_a_mic_code_is_a_new_request() -> None:
    desk = TvDesk()
    desk.ask_mic()
    first = desk.state(0)["mic"]
    desk.ask_mic()
    assert first >= 1
    assert desk.state(0)["mic"] > first


def test_the_routes_register_ask_and_leave(client: TestClient) -> None:
    assert client.put("/api/v1/tv/remotes/remote-abc123", headers=OWN).status_code == 204
    assert client.post("/api/v1/tv/mic", headers=OWN).status_code == 204
    assert client.delete("/api/v1/tv/remotes/remote-abc123", headers=OWN).status_code == 204


@pytest.mark.parametrize(
    ("method", "path"),
    [("PUT", "/api/v1/tv/remotes/remote-abc123"), ("DELETE", "/api/v1/tv/remotes/remote-abc123"), ("POST", "/api/v1/tv/mic")],
)
def test_another_sites_page_cannot_change_the_desk(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path, headers=OTHER).status_code == 403


def test_a_remote_id_must_be_a_plain_token(client: TestClient) -> None:
    assert client.put("/api/v1/tv/remotes/a", headers=OWN).status_code == 422
    assert client.put("/api/v1/tv/remotes/" + "x" * 80, headers=OWN).status_code == 422


@pytest.mark.asyncio
async def test_the_event_stream_sends_the_state_then_each_change() -> None:
    desk = TvDesk()
    open_for = iter([False, False, True])
    events = tv_events(desk, lambda: asyncio.sleep(0, next(open_for)), keepalive=0.05)
    first = await anext(events)
    assert first == f"event: tv\ndata: {json.dumps({'remotes': 0, 'mic': 0})}\n\n"
    assert await anext(events) == ": keepalive\n\n"
    desk.beat("remote-one", time.monotonic())  # the stream reads the clock the routes write with
    assert await anext(events) == f"event: tv\ndata: {json.dumps({'remotes': 1, 'mic': 0})}\n\n"
    with pytest.raises(StopAsyncIteration):
        await anext(events)

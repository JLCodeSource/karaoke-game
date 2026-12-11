"""Several phones in one room: a seat each, with its own signalling (real app, no database)."""

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession
from test_phone import PEER, _open, _refusal

from phone_routes import CLOSE_TAKEN


def _hello(guest: WebSocketTestSession) -> str:
    """A phone's first message: its resume secret and its seat. Returns the seat's id."""
    hello = guest.receive_json()
    assert hello["type"] == "resume"
    return str(hello["seat"]["id"])


def test_two_phones_share_a_room_each_with_its_own_seat(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHONE_MAX_SEATS", "2")
    room, player, phone = _open(client)
    url = PEER.format(room, "phone", phone)
    with (
        client.websocket_connect(PEER.format(room, "player", player)) as host,
        client.websocket_connect(url) as first,
    ):
        one = _hello(first)
        assert host.receive_json()["seat"]["id"] == one
        first.receive_json()  # the player is there
        with client.websocket_connect(url) as second:
            two = _hello(second)
            assert one != two
            assert host.receive_json()["seat"]["id"] == two
            second.receive_json()
            assert _refusal(client, url) == CLOSE_TAKEN  # both seats are taken

            second.send_json({"type": "offer", "sdp": "b"})
            assert host.receive_json() == {"type": "offer", "sdp": "b", "seat": two}
            host.send_json({"type": "answer", "sdp": "for b", "seat": two})
            host.send_json({"type": "answer", "sdp": "for a", "seat": one})
            assert second.receive_json() == {"type": "answer", "sdp": "for b"}
            assert first.receive_json() == {"type": "answer", "sdp": "for a"}
        gone = host.receive_json()
        assert (gone["state"], gone["seat"]["id"]) == ("left", two)


def test_a_player_that_joins_hears_of_every_phone_already_there(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHONE_MAX_SEATS", "2")
    room, player, phone = _open(client)
    url = PEER.format(room, "phone", phone)
    with client.websocket_connect(url) as first, client.websocket_connect(url) as second:
        ids = [_hello(first), _hello(second)]
        with client.websocket_connect(PEER.format(room, "player", player)) as host:
            assert [host.receive_json()["seat"]["id"] for _ in ids] == ids
            assert first.receive_json() == second.receive_json() == {"type": "peer", "state": "joined"}


def test_a_message_for_a_seat_that_is_not_there_goes_nowhere(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHONE_MAX_SEATS", "2")
    room, player, phone = _open(client)
    with (
        client.websocket_connect(PEER.format(room, "player", player)) as host,
        client.websocket_connect(PEER.format(room, "phone", phone)) as guest,
    ):
        one = _hello(guest)
        host.receive_json()
        guest.receive_json()
        host.send_json({"type": "answer", "sdp": "lost", "seat": "nobody"})
        host.send_json({"type": "answer", "sdp": "found", "seat": one})
        assert guest.receive_json() == {"type": "answer", "sdp": "found"}

"""The phone link: pairing and the relay between the player page and the phone page (real app, no database)."""

import re
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from phone_routes import CLOSE_BAD_TOKEN, CLOSE_NO_ROOM, CLOSE_REPLACED, MAX_ROOMS, get_rooms

PEER = "/api/v1/phone/rooms/{}/ws?role={}&token={}"


def _open(client: TestClient) -> tuple[str, str, str]:
    """(room, player token, phone token), the phone's from the join link as the QR code carries it."""
    body = client.post("/api/v1/phone/rooms", headers={"host": "192.168.1.50:8443"}).json()
    fragment = parse_qs(urlsplit(body["join_url"]).fragment)
    return body["room"], body["player_token"], fragment["token"][0]


def test_opening_a_room_gives_a_join_link_and_qr_code(client: TestClient) -> None:
    response = client.post(
        "/api/v1/phone/rooms",
        headers={"host": "internal:5000", "x-forwarded-proto": "https", "x-forwarded-host": "192.168.1.50:8443"},
    )
    assert response.status_code == 201
    body = response.json()
    link = urlsplit(body["join_url"])
    assert (link.scheme, link.netloc, link.path) == ("https", "192.168.1.50:8443", "/phone.html")
    assert parse_qs(link.fragment)["room"] == [body["room"]]
    assert "?" not in body["join_url"], "the token travels in the fragment, not the query"
    assert re.match(r"<svg", body["qr_svg"])
    assert body["player_token"] not in body["join_url"]


def test_wrong_token_and_unknown_room_are_refused(client: TestClient) -> None:
    room, player, phone = _open(client)
    for url, code in (
        (PEER.format(room, "player", phone), CLOSE_BAD_TOKEN),
        (PEER.format("nope", "player", player), CLOSE_NO_ROOM),
    ):
        with pytest.raises(WebSocketDisconnect) as refused, client.websocket_connect(url):
            pass
        assert refused.value.code == code


def test_signalling_and_audio_are_relayed_and_joins_announced(client: TestClient) -> None:
    room, player, phone = _open(client)
    with client.websocket_connect(PEER.format(room, "player", player)) as host:
        with client.websocket_connect(PEER.format(room, "phone", phone)) as guest:
            assert host.receive_json() == {"type": "peer", "state": "joined"}
            assert guest.receive_json() == {"type": "peer", "state": "joined"}
            host.send_text('{"type":"offer","sdp":"x"}')
            assert guest.receive_json() == {"type": "offer", "sdp": "x"}
            guest.send_text('{"type":"answer","sdp":"y"}')
            assert host.receive_json() == {"type": "answer", "sdp": "y"}
            guest.send_bytes(b"\x1aE\xdf\xa3 chunk")
            assert host.receive_bytes() == b"\x1aE\xdf\xa3 chunk"
        assert host.receive_json() == {"type": "peer", "state": "left"}


def test_the_player_cannot_push_binary_to_the_phone(client: TestClient) -> None:
    room, player, phone = _open(client)
    with (
        client.websocket_connect(PEER.format(room, "player", player)) as host,
        client.websocket_connect(PEER.format(room, "phone", phone)) as guest,
    ):
        host.receive_json()
        guest.receive_json()
        host.send_bytes(b"nope")
        host.send_text('{"type":"offer"}')
        assert guest.receive_json() == {"type": "offer"}


def test_a_reconnecting_phone_replaces_the_old_connection(client: TestClient) -> None:
    room, player, phone = _open(client)
    with client.websocket_connect(PEER.format(room, "player", player)) as host:
        with client.websocket_connect(PEER.format(room, "phone", phone)) as old:
            assert host.receive_json()["state"] == "joined"
            assert old.receive_json()["state"] == "joined"
            with client.websocket_connect(PEER.format(room, "phone", phone)) as new:
                assert host.receive_json()["state"] == "joined"
                with pytest.raises(WebSocketDisconnect) as replaced:
                    old.receive_json()
                assert replaced.value.code == CLOSE_REPLACED
                new.send_text('{"type":"hello"}')
                assert host.receive_json() == {"type": "hello"}
        assert host.receive_json() == {"type": "peer", "state": "left"}


def test_only_the_newest_rooms_are_kept(client: TestClient) -> None:
    first, _, _ = _open(client)
    for _ in range(MAX_ROOMS):
        _open(client)
    assert get_rooms().get(first) is None

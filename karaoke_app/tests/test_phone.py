"""The phone link: pairing and the relay between the player page and the phone page (real app, no database)."""

import os
import re
import socket
from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast
from urllib.parse import parse_qs, urlsplit

import pytest
import segno
from conftest import API_KEY
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect

import phone_routes
from phone_routes import (
    CLOSE_BAD_MESSAGE,
    CLOSE_BAD_ORIGIN,
    CLOSE_BAD_TOKEN,
    CLOSE_NO_ROOM,
    CLOSE_RATE_LIMITED,
    CLOSE_RELEASED,
    CLOSE_REPLACED,
    CLOSE_TAKEN,
    CLOSE_TOO_BIG,
    Room,
    Rooms,
    get_rooms,
)
from settings import (
    DEFAULT_PHONE_IDLE_MINUTES,
    DEFAULT_PHONE_JOIN_ATTEMPTS_PER_WINDOW,
    DEFAULT_PHONE_MAX_BYTES_PER_SECOND,
    DEFAULT_PHONE_MAX_FRAME_BYTES,
    DEFAULT_PHONE_MAX_MESSAGES_PER_SECOND,
    DEFAULT_PHONE_MAX_ROOMS,
    DEFAULT_PHONE_MAX_ROOMS_PER_ADDRESS,
    DEFAULT_PHONE_ROOM_HOURS,
    DEFAULT_PHONE_SEAT_GRACE_SECONDS,
    get_settings,
)

if TYPE_CHECKING:
    from fastapi import WebSocket

PEER = "/api/v1/phone/rooms/{}/ws?role={}&token={}"


@pytest.fixture(autouse=True)
def _one_seat(monkeypatch: pytest.MonkeyPatch) -> None:
    """These are about the link with one phone: a room with one seat (several are test_phone_seats.py's)."""
    monkeypatch.setenv("PHONE_MAX_SEATS", "1")


def _open(client: TestClient) -> tuple[str, str, str]:
    """(room, player token, phone token), the phone's from the join link as the QR code carries it."""
    body = client.post("/api/v1/phone/rooms", headers={"host": "192.0.2.50:8443"}).json()
    fragment = parse_qs(urlsplit(body["join_url"]).fragment)
    return body["room"], body["player_token"], fragment["token"][0]


def _hello(guest: WebSocketTestSession) -> tuple[str, str]:
    """The first message a phone is sent: the secret it must show to take its seat again, and the seat's id."""
    hello = guest.receive_json()
    assert hello["type"] == "resume"
    return str(hello["secret"]), str(hello["seat"]["id"])


def _resume_secret(guest: WebSocketTestSession) -> str:
    return _hello(guest)[0]


def _refusal(client: TestClient, url: str) -> int:
    """The close code that turns ``url`` away, at the upgrade or just after it (as test_a_turned_away_page_hears_why)."""
    with pytest.raises(WebSocketDisconnect) as refused, client.websocket_connect(url) as turned_away:
        turned_away.receive_text()
    return refused.value.code


def _heard(host: WebSocketTestSession) -> dict[str, object]:
    """The player's next message, without the seat it is about (test_phone_seats.py checks that)."""
    message: dict[str, object] = host.receive_json()
    assert message.pop("seat")
    return message


@contextmanager
def _paired(client: TestClient) -> Iterator[tuple[WebSocketTestSession, WebSocketTestSession]]:
    """The player's and the phone's connections to a new room, both past the "joined" announcements."""
    room, player, phone = _open(client)
    with (
        client.websocket_connect(PEER.format(room, "player", player)) as host,
        client.websocket_connect(PEER.format(room, "phone", phone)) as guest,
    ):
        host.receive_json()
        _resume_secret(guest)
        guest.receive_json()
        yield host, guest


def test_opening_a_room_gives_a_join_link_and_qr_code(client: TestClient) -> None:
    response = client.post(
        "/api/v1/phone/rooms",
        headers={"host": "internal:5000", "x-forwarded-proto": "https", "x-forwarded-host": "192.0.2.50:8443"},
    )
    assert response.status_code == 201
    body = response.json()
    link = urlsplit(body["join_url"])
    assert (link.scheme, link.netloc, link.path) == ("https", "192.0.2.50:8443", "/phone.html")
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
        assert _refusal(client, url) == code


def test_a_turned_away_page_hears_why(client: TestClient) -> None:
    """A browser sees a close code only on a socket that opened (a refused upgrade is an HTTP 403 and code 1006), so the
    refusals phone.html explains (wrong token, ended room, another phone live) are accepted and closed with the code."""
    room, player, phone = _open(client)
    with (
        client.websocket_connect(PEER.format(room, "player", player)) as host,
        client.websocket_connect(PEER.format(room, "phone", phone)) as guest,
    ):
        host.receive_json()
        _resume_secret(guest)
        for url, code in (
            (PEER.format(room, "phone", player), CLOSE_BAD_TOKEN),
            (PEER.format("nope", "phone", phone), CLOSE_NO_ROOM),
            (PEER.format(room, "phone", phone), CLOSE_TAKEN),
        ):
            with client.websocket_connect(url) as turned_away:  # the upgrade is accepted...
                with pytest.raises(WebSocketDisconnect) as closed:
                    turned_away.receive_text()  # ...and closed with the reason, before anything is sent
                assert closed.value.code == code
        guest.send_text('{"type":"candidate"}')  # the live phone was not disturbed
        assert _heard(host) == {"type": "candidate"}


@pytest.mark.parametrize("origin", ["https://evil.example", "null", "http://testserver.evil.example"])
def test_a_cross_origin_upgrade_is_refused_even_with_the_right_token(client: TestClient, origin: str) -> None:
    room, player, _ = _open(client)
    with (
        pytest.raises(WebSocketDisconnect) as refused,
        client.websocket_connect(PEER.format(room, "player", player), headers={"origin": origin}),
    ):
        pass
    assert refused.value.code == CLOSE_BAD_ORIGIN


def test_a_same_origin_upgrade_and_one_without_an_origin_are_accepted(client: TestClient) -> None:
    room, player, phone = _open(client)
    with (
        client.websocket_connect(PEER.format(room, "player", player), headers={"origin": "http://testserver"}) as host,
        client.websocket_connect(PEER.format(room, "phone", phone)) as guest,  # a script sends no Origin
    ):
        assert _heard(host) == {"type": "peer", "state": "joined"}
        _resume_secret(guest)
        assert guest.receive_json() == {"type": "peer", "state": "joined"}


def test_signalling_and_audio_are_relayed_and_joins_announced(client: TestClient) -> None:
    room, player, phone = _open(client)
    with client.websocket_connect(PEER.format(room, "player", player)) as host:
        with client.websocket_connect(PEER.format(room, "phone", phone)) as guest:
            assert _heard(host) == {"type": "peer", "state": "joined"}
            _resume_secret(guest)
            assert guest.receive_json() == {"type": "peer", "state": "joined"}
            host.send_text('{"type":"offer","sdp":"x"}')
            assert guest.receive_json() == {"type": "offer", "sdp": "x"}
            guest.send_text('{"type":"answer","sdp":"y"}')
            assert _heard(host) == {"type": "answer", "sdp": "y"}
            guest.send_bytes(b"\x1aE\xdf\xa3 chunk")
            assert host.receive_bytes() == b"\x1aE\xdf\xa3 chunk"
        assert _heard(host) == {"type": "peer", "state": "left"}


@pytest.mark.parametrize("oversized", ["text", "bytes"])
def test_an_oversized_message_closes_the_connection_and_is_not_relayed(client: TestClient, oversized: str) -> None:
    with _paired(client) as (host, guest):
        if oversized == "text":
            guest.send_text('{"type":"candidate","pad":"' + "x" * DEFAULT_PHONE_MAX_FRAME_BYTES + '"}')
        else:
            guest.send_bytes(b"x" * (DEFAULT_PHONE_MAX_FRAME_BYTES + 1))
        guest.send_text('{"type":"candidate"}')  # after the close: never relayed
        assert _heard(host) == {"type": "peer", "state": "left"}
        with pytest.raises(WebSocketDisconnect) as closed:
            guest.receive_json()
        assert closed.value.code == CLOSE_TOO_BIG


@pytest.mark.parametrize("kind", ["many small messages", "a few big ones"])
def test_a_flood_closes_the_connection_after_the_allowance(client: TestClient, kind: str) -> None:
    with _paired(client) as (host, guest):
        if kind == "many small messages":
            allowed = DEFAULT_PHONE_MAX_MESSAGES_PER_SECOND
            for _ in range(allowed + 20):
                guest.send_text('{"type":"candidate"}')
            relayed = [host.receive_json() for _ in range(allowed)]
        else:
            allowed = DEFAULT_PHONE_MAX_BYTES_PER_SECOND // DEFAULT_PHONE_MAX_FRAME_BYTES
            for _ in range(allowed + 2):
                guest.send_bytes(b"x" * DEFAULT_PHONE_MAX_FRAME_BYTES)
            relayed = [host.receive_bytes() for _ in range(allowed)]
        assert len(relayed) == allowed
        assert _heard(host) == {"type": "peer", "state": "left"}  # the flood past the allowance was cut off
        with pytest.raises(WebSocketDisconnect) as closed:
            guest.receive_json()
        assert closed.value.code == CLOSE_RATE_LIMITED


@pytest.mark.parametrize(
    ("sender", "frame"),
    [
        ("phone", "not json"),
        ("phone", "[1, 2]"),
        ("phone", '{"no":"type"}'),
        ("phone", '{"type":"pitch","hz":440}'),  # the phone sends no pitch: the player works it out from the audio
        ("phone", '{"type":"record-state","state":"on"}'),  # the player's word, not the phone's
        ("phone", '{"type":"stall"}'),  # the player says when the media has stopped
        ("player", '{"type":"record","on":true}'),  # the phone's word, not the player's
        ("player", '{"type":"shell","cmd":"x"}'),
    ],
)
def test_a_frame_that_is_not_for_that_side_closes_the_connection(client: TestClient, sender: str, frame: str) -> None:
    with _paired(client) as (host, guest):
        rogue, victim = (guest, host) if sender == "phone" else (host, guest)
        rogue.send_text(frame)
        rogue.send_text('{"type":"candidate"}')  # after the close: never relayed
        assert (_heard(victim) if sender == "phone" else victim.receive_json()) == {"type": "peer", "state": "left"}
        with pytest.raises(WebSocketDisconnect) as closed:
            rogue.receive_json()
        assert closed.value.code == CLOSE_BAD_MESSAGE


def test_the_player_cannot_push_binary_to_the_phone(client: TestClient) -> None:
    with _paired(client) as (host, guest):
        host.send_bytes(b"nope")
        host.send_text('{"type":"offer"}')
        assert guest.receive_json() == {"type": "offer"}


def test_the_first_phone_is_given_a_resume_secret_that_is_not_the_token(client: TestClient) -> None:
    room, player, phone = _open(client)
    with (
        client.websocket_connect(PEER.format(room, "player", player)),
        client.websocket_connect(PEER.format(room, "phone", phone)) as guest,
    ):
        secret = _resume_secret(guest)
    assert len(secret) >= 32
    assert secret != phone
    other_room, other_player, other_phone = _open(client)
    with (
        client.websocket_connect(PEER.format(other_room, "player", other_player)),
        client.websocket_connect(PEER.format(other_room, "phone", other_phone)) as guest,
    ):
        assert _resume_secret(guest) != secret


def test_a_second_scan_is_refused_while_the_first_phone_is_live(client: TestClient) -> None:
    room, player, phone = _open(client)
    with (
        client.websocket_connect(PEER.format(room, "player", player)) as host,
        client.websocket_connect(PEER.format(room, "phone", phone)) as guest,
    ):
        host.receive_json()
        _resume_secret(guest)
        guest.receive_json()
        for url in (PEER.format(room, "phone", phone), PEER.format(room, "phone", phone) + "&resume=guess"):
            assert _refusal(client, url) == CLOSE_TAKEN
        guest.send_text('{"type":"candidate"}')  # the first phone is still the one in the room
        assert _heard(host) == {"type": "candidate"}


def test_a_phone_that_shows_its_secret_replaces_its_own_dead_connection(client: TestClient) -> None:
    room, player, phone = _open(client)
    with client.websocket_connect(PEER.format(room, "player", player)) as host:
        with client.websocket_connect(PEER.format(room, "phone", phone)) as old:
            assert host.receive_json()["state"] == "joined"
            secret = _resume_secret(old)
            assert old.receive_json()["state"] == "joined"
            with client.websocket_connect(PEER.format(room, "phone", phone) + f"&resume={secret}") as new:
                assert host.receive_json()["state"] == "joined"
                with pytest.raises(WebSocketDisconnect) as replaced:
                    old.receive_json()
                assert replaced.value.code == CLOSE_REPLACED
                assert _resume_secret(new) == secret, "the phone keeps the one secret it holds"
                new.send_text('{"type":"candidate"}')
                assert _heard(host) == {"type": "candidate"}
        assert _heard(host) == {"type": "peer", "state": "left"}


def test_a_phone_that_left_keeps_its_seat_for_a_grace_period(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """A dropped or disconnected phone is not replaced by another scan at once: its singer may be coming back."""
    clock = Clock(monkeypatch)
    room, player, phone = _open(client)
    with client.websocket_connect(PEER.format(room, "player", player)):
        with client.websocket_connect(PEER.format(room, "phone", phone)) as first:
            secret = _resume_secret(first)
        clock.now += DEFAULT_PHONE_SEAT_GRACE_SECONDS - 1
        assert _refusal(client, PEER.format(room, "phone", phone)) == CLOSE_TAKEN
        with client.websocket_connect(PEER.format(room, "phone", phone) + f"&resume={secret}") as again:
            assert _resume_secret(again) == secret
        clock.now += DEFAULT_PHONE_SEAT_GRACE_SECONDS - 1  # counted from the last time it left, not the first
        assert _refusal(client, PEER.format(room, "phone", phone)) == CLOSE_TAKEN


def test_once_the_grace_period_is_over_a_new_scan_is_admitted_with_a_new_secret(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = Clock(monkeypatch)
    room, player, phone = _open(client)
    with client.websocket_connect(PEER.format(room, "player", player)):
        with client.websocket_connect(PEER.format(room, "phone", phone)) as first:
            first_secret = _resume_secret(first)
        clock.now += DEFAULT_PHONE_SEAT_GRACE_SECONDS + 1
        with client.websocket_connect(PEER.format(room, "phone", phone)) as second:  # a fresh scan, no secret
            assert _resume_secret(second) != first_secret
            url = PEER.format(room, "phone", phone) + f"&resume={first_secret}"
            assert _refusal(client, url) == CLOSE_TAKEN  # the first phone's secret no longer opens the room


def test_a_new_singers_player_frees_a_seat_still_held_for_a_dropped_phone(client: TestClient) -> None:
    room, player, phone = _open(client)
    with client.websocket_connect(PEER.format(room, "player", player)):
        with client.websocket_connect(PEER.format(room, "phone", phone)) as first:
            secret = _resume_secret(first)
        with (
            client.websocket_connect(PEER.format(room, "player", player) + "&release=1"),
            client.websocket_connect(PEER.format(room, "phone", phone)) as next_singer,
        ):
            assert _resume_secret(next_singer) != secret


def test_a_player_for_a_new_singer_releases_the_last_singers_phone(client: TestClient) -> None:
    """The TV's next turn has someone else singing: its player joins with ``release`` and the room is free to scan."""
    room, player, phone = _open(client)
    with (
        client.websocket_connect(PEER.format(room, "player", player)) as first_turn,
        client.websocket_connect(PEER.format(room, "phone", phone)) as last_singer,
    ):
        first_turn.receive_json()
        secret = _resume_secret(last_singer)
        last_singer.receive_json()
        with client.websocket_connect(PEER.format(room, "player", player) + "&release=1"):
            with pytest.raises(WebSocketDisconnect) as released:
                last_singer.receive_json()  # closed before it could hear the new player join
            assert released.value.code == CLOSE_RELEASED
            with client.websocket_connect(PEER.format(room, "phone", phone)) as next_singer:  # a fresh scan
                assert _resume_secret(next_singer) != secret
                url = PEER.format(room, "phone", phone) + f"&resume={secret}"
                assert _refusal(client, url) == CLOSE_TAKEN  # the last singer's phone cannot take the room back


def test_a_player_for_the_same_singer_keeps_the_phone(client: TestClient) -> None:
    """Without ``release`` the next turn's player only replaces the last one: the phone hears it join and stays."""
    room, player, phone = _open(client)
    with (
        client.websocket_connect(PEER.format(room, "player", player)),
        client.websocket_connect(PEER.format(room, "phone", phone)) as singer,
    ):
        _resume_secret(singer)
        singer.receive_json()
        with client.websocket_connect(PEER.format(room, "player", player)) as next_turn:
            assert _heard(next_turn) == {"type": "peer", "state": "joined"}
            assert singer.receive_json() == {"type": "peer", "state": "joined"}


def test_only_the_player_can_release_the_phone(client: TestClient) -> None:
    room, player, phone = _open(client)
    with (
        client.websocket_connect(PEER.format(room, "player", player)) as host,
        client.websocket_connect(PEER.format(room, "phone", phone) + "&release=1") as singer,
    ):
        host.receive_json()
        secret = _resume_secret(singer)
        singer.receive_json()
        with client.websocket_connect(PEER.format(room, "phone", phone) + f"&resume={secret}&release=1") as again:
            assert _resume_secret(again) == secret, "a phone's release asks for nothing"


def test_a_phone_that_dropped_resumes_with_its_secret(client: TestClient) -> None:
    room, player, phone = _open(client)
    with client.websocket_connect(PEER.format(room, "player", player)):
        with client.websocket_connect(PEER.format(room, "phone", phone)) as first:
            secret = _resume_secret(first)
        with client.websocket_connect(PEER.format(room, "phone", phone) + f"&resume={secret}") as again:
            assert _resume_secret(again) == secret


def _open_rooms(monkeypatch: pytest.MonkeyPatch, owners: list[str]) -> tuple[Rooms, list[Room]]:
    """A fresh table with one room opened for each owner in turn, a second apart so "oldest" is never a tie."""
    clock = Clock(monkeypatch)
    rooms = Rooms()
    opened = []
    for owner in owners:
        clock.now += 1
        opened.append(rooms.open(owner))
    return rooms, opened


def test_only_the_newest_rooms_are_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    # each room from its own address, so no quota is reached
    rooms, opened = _open_rooms(monkeypatch, [f"addr:192.0.2.{number}" for number in range(DEFAULT_PHONE_MAX_ROOMS + 1)])
    assert rooms.get(opened[0].code) is None
    assert all(rooms.get(room.code) is not None for room in opened[1:])


def test_an_address_over_its_quota_loses_its_own_oldest_room(monkeypatch: pytest.MonkeyPatch) -> None:
    rooms, opened = _open_rooms(monkeypatch, ["addr:192.0.2.7"] * (DEFAULT_PHONE_MAX_ROOMS_PER_ADDRESS + 1))
    assert rooms.get(opened[0].code) is None
    assert all(rooms.get(room.code) is not None for room in opened[1:])


def test_a_busy_address_never_pushes_out_another_guests_room(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = Clock(monkeypatch)
    rooms = Rooms()
    guest = rooms.open("addr:192.0.2.1")  # the oldest room of all
    busy = []
    for _ in range(DEFAULT_PHONE_MAX_ROOMS_PER_ADDRESS * 3):
        clock.now += 1
        busy.append(rooms.open("addr:192.0.2.7"))
    assert rooms.get(guest.code) is guest
    live = [room for room in busy if rooms.get(room.code) is not None]
    assert live == busy[-DEFAULT_PHONE_MAX_ROOMS_PER_ADDRESS:], "the newest rooms stay, the oldest of that address went first"


def _night(monkeypatch: pytest.MonkeyPatch, owners: list[str]) -> tuple[Rooms, Room, list[Room]]:
    """The TV's room, opened first and in use all night, then newer rooms (one per owner) that nobody uses."""
    clock = Clock(monkeypatch)
    rooms = Rooms()
    tv = rooms.open(owners[0])
    others = []
    for owner in owners[1:]:
        clock.now += 1
        tv.touch()  # the TV's room keeps being used
        others.append(rooms.open(owner))
    clock.now += 1
    tv.touch()
    return rooms, tv, others


def test_an_address_over_its_quota_keeps_its_busy_room_and_loses_the_stalest(monkeypatch: pytest.MonkeyPatch) -> None:
    rooms, tv, idle = _night(monkeypatch, ["addr:192.0.2.7"] * DEFAULT_PHONE_MAX_ROOMS_PER_ADDRESS)
    rooms.open("addr:192.0.2.7")
    assert rooms.get(tv.code) is tv, "the TV's busy night room was evicted"
    assert rooms.get(idle[0].code) is None, "the stalest room goes"


def test_a_full_table_keeps_the_busy_room_and_loses_the_stalest(monkeypatch: pytest.MonkeyPatch) -> None:
    owners = [f"addr:192.0.2.{number}" for number in range(DEFAULT_PHONE_MAX_ROOMS)]
    rooms, tv, idle = _night(monkeypatch, owners)
    rooms.open("addr:192.0.2.250")
    assert rooms.get(tv.code) is tv, "the TV's busy night room was evicted"
    assert rooms.get(idle[0].code) is None, "the stalest room goes"


def test_a_connected_room_is_evicted_last_however_long_since_it_was_touched(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = Clock(monkeypatch)
    rooms = Rooms()
    connected = rooms.open("addr:192.0.2.7")
    connected.sockets["player"] = cast("WebSocket", object())  # the TV is in it, quietly
    idle = []
    for _ in range(DEFAULT_PHONE_MAX_ROOMS_PER_ADDRESS - 1):
        clock.now += 1
        idle.append(rooms.open("addr:192.0.2.7"))
        idle[-1].touch()
    clock.now += 1
    rooms.open("addr:192.0.2.7")
    assert rooms.get(connected.code) is connected, "a room with someone in it was evicted"
    assert rooms.get(idle[0].code) is None


def test_the_quota_counts_the_address_that_opened_the_room(client: TestClient) -> None:
    first, _, _ = _open(client)
    for _ in range(DEFAULT_PHONE_MAX_ROOMS_PER_ADDRESS):  # the test client is one address
        _open(client)
    assert get_rooms().get(first) is None


LAN = "192.0.2.101"


def _join(client: TestClient, host: str, **headers: str) -> str:
    """The link a player page reached at ``host`` is given for the phone."""
    return str(client.post("/api/v1/phone/rooms", headers={"host": host, **headers}).json()["join_url"])


@pytest.fixture
def lan(monkeypatch: pytest.MonkeyPatch) -> str:
    """No configuration (the autouse _env fixture clears it), and the machine's LAN address is known."""
    monkeypatch.setattr(phone_routes, "lan_address", lambda: LAN)
    return LAN


@pytest.mark.parametrize("host", ["localhost:8000", "127.0.0.1:8000", "[::1]:8000", "localhost"])
def test_a_player_opened_on_localhost_gives_the_lan_address(client: TestClient, lan: str, host: str) -> None:
    link = urlsplit(_join(client, host))
    assert link.hostname == lan
    assert link.scheme == "http"
    assert link.port == (int(host.rsplit(":", 1)[1]) if host.rsplit(":", 1)[-1].isdigit() else None)


@pytest.mark.usefixtures("lan")
def test_a_player_opened_by_its_lan_address_keeps_it(client: TestClient) -> None:
    assert urlsplit(_join(client, "192.0.2.9:8000")).netloc == "192.0.2.9:8000"


@pytest.mark.usefixtures("lan")
def test_karaoke_host_overrides_the_detected_address(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KARAOKE_HOST", "sing.example.org")
    assert urlsplit(_join(client, "localhost:8000")).netloc == "sing.example.org:8000"
    assert urlsplit(_join(client, "192.0.2.9:8000")).hostname == "sing.example.org"


def test_a_loopback_karaoke_host_is_ignored(client: TestClient, lan: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KARAOKE_HOST", "localhost")  # the compose default
    assert urlsplit(_join(client, "localhost:8000")).hostname == lan


def test_with_https_on_the_link_uses_https_on_the_https_port(
    client: TestClient, lan: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("KARAOKE_HTTPS", "1")
    monkeypatch.setenv("HTTPS_PORT", "9443")
    link = urlsplit(_join(client, "localhost:8000"))
    assert (link.scheme, link.hostname, link.port) == ("https", lan, 9443)
    monkeypatch.setenv("KARAOKE_HOST", "192.0.2.50")
    assert urlsplit(_join(client, "localhost:8000")).netloc == "192.0.2.50:9443"
    monkeypatch.setenv("HTTPS_PORT", "443")
    assert urlsplit(_join(client, "localhost:8000")).netloc == "192.0.2.50"


def test_a_player_reached_through_caddy_on_localhost_gets_the_lan_address(client: TestClient, lan: str) -> None:
    link = urlsplit(_join(client, "internal:5000", **{"x-forwarded-proto": "https", "x-forwarded-host": "localhost:8443"}))
    assert (link.scheme, link.hostname, link.port) == ("https", lan, 8443)


def test_lan_address_is_a_private_non_loopback_address() -> None:
    found = phone_routes.lan_address()
    assert found is None or not found.startswith("127.")


def test_lan_address_is_not_looked_for_inside_a_container(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(phone_routes, "_in_container", lambda: True)
    assert phone_routes.lan_address() is None


class _FakeProbe:
    """A UDP socket whose route lookup answers with ``address`` (or fails when it is None)."""

    def __init__(self, address: str | None) -> None:
        self.address = address

    def __enter__(self) -> "_FakeProbe":
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def connect(self, _target: tuple[str, int]) -> None:
        if self.address is None:
            raise OSError

    def getsockname(self) -> tuple[str, int]:
        return (str(self.address), 0)


@pytest.mark.parametrize(("answer", "expected"), [("192.0.2.7", "192.0.2.7"), ("127.0.0.1", None), (None, None)])
def test_lan_address_is_the_default_route_address(
    monkeypatch: pytest.MonkeyPatch, answer: str | None, expected: str | None
) -> None:
    monkeypatch.setattr(phone_routes, "_in_container", lambda: False)
    monkeypatch.setattr(socket, "socket", lambda *_: _FakeProbe(answer))
    assert phone_routes.lan_address() == expected


def test_in_container_looks_for_dockerenv(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os.path, "exists", lambda path: path == "/.dockerenv")
    assert phone_routes._in_container() is True  # noqa: SLF001


def test_an_ipv6_host_is_bracketed(client: TestClient) -> None:
    assert urlsplit(_join(client, "[2001:db8::5]:8000")).netloc == "[2001:db8::5]:8000"


def _remote(client: TestClient, host: str, **headers: str) -> dict[str, object]:
    """The remote's address and QR code a TV page reached at ``host`` shows."""
    response = client.get("/api/v1/phone/remote", headers={"host": host, **headers})
    assert response.status_code == 200
    body: dict[str, object] = response.json()
    return body


@pytest.mark.usefixtures("lan")
def test_the_remote_link_is_the_plain_address_when_https_is_off(client: TestClient) -> None:
    body = _remote(client, "localhost:8000")
    assert body["url"] == f"http://{LAN}:8000/remote.html"
    assert body["https"] is False


def test_the_remote_link_is_https_on_the_https_port_when_https_is_on(
    client: TestClient, lan: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("KARAOKE_HTTPS", "1")
    monkeypatch.setenv("HTTPS_PORT", "9443")
    body = _remote(client, "localhost:8000")
    assert body["url"] == f"https://{lan}:9443/remote.html"
    assert body["https"] is True
    monkeypatch.setenv("KARAOKE_HOST", "192.0.2.50")
    assert _remote(client, "localhost:8000")["url"] == "https://192.0.2.50:9443/remote.html"


@pytest.mark.usefixtures("lan")
def test_a_tv_reached_through_caddy_without_the_https_setting_still_gets_an_https_link(client: TestClient) -> None:
    body = _remote(client, "internal:5000", **{"x-forwarded-proto": "https", "x-forwarded-host": "192.0.2.9:8443"})
    assert (body["url"], body["https"]) == ("https://192.0.2.9:8443/remote.html", True)


@pytest.mark.usefixtures("lan")
def test_the_remote_qr_code_is_a_complete_svg_that_scales(client: TestClient) -> None:
    _assert_scaling_qr(str(_remote(client, "localhost:8000")["qr_svg"]), f"http://{LAN}:8000/remote.html")


def _assert_scaling_qr(svg: str, text: str) -> None:
    """``svg`` is a whole QR code of ``text`` with a ``viewBox`` and no fixed size, so CSS can scale it without cropping."""
    opening = re.match(r"<svg\b[^>]*>", svg)
    assert opening, svg[:80]
    assert not re.search(r"\s(width|height)=", opening[0]), "a fixed size is what cropped the account page's code"
    box = re.search(r'viewBox="0 0 (\d+) (\d+)"', opening[0])
    assert box, opening[0]
    width, height = int(box[1]), int(box[2])
    assert width == height
    assert width == segno.make(text, error="m").symbol_size(border=4)[0], "the viewBox covers the symbol and its quiet zone"


def test_the_phone_join_qr_code_is_a_complete_svg_that_scales(client: TestClient) -> None:
    body = client.post("/api/v1/phone/rooms", headers={"host": "192.0.2.50:8443"}).json()
    _assert_scaling_qr(body["qr_svg"], body["join_url"])


class Clock:
    """A clock the room code reads instead of the real one (only ``phone_routes`` sees it: the event loop keeps real time)."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.now = 1000.0
        monkeypatch.setattr(phone_routes, "time", SimpleNamespace(monotonic=lambda: self.now))


def test_a_room_nobody_is_in_ends_when_it_has_been_idle(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = Clock(monkeypatch)
    room, player, _ = _open(client)
    clock.now += DEFAULT_PHONE_IDLE_MINUTES * 60 + 1
    assert _refusal(client, PEER.format(room, "player", player)) == CLOSE_NO_ROOM


def test_a_room_in_use_is_not_idle(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = Clock(monkeypatch)
    room, player, phone = _open(client)
    with (
        client.websocket_connect(PEER.format(room, "player", player)) as host,
        client.websocket_connect(PEER.format(room, "phone", phone)) as guest,
    ):
        host.receive_json()
        _resume_secret(guest)
        guest.receive_json()
        clock.now += DEFAULT_PHONE_IDLE_MINUTES * 60 + 1
        guest.send_text('{"type":"candidate"}')
        assert _heard(host) == {"type": "candidate"}
    with client.websocket_connect(PEER.format(room, "player", player)):  # just left: the room is still there
        pass


def test_a_room_ends_after_its_hours_even_while_connected(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = Clock(monkeypatch)
    with _paired(client) as (host, guest):
        clock.now += DEFAULT_PHONE_ROOM_HOURS * 3600 + 1
        guest.send_text('{"type":"candidate"}')  # the room is over: not relayed
        assert _heard(host) == {"type": "peer", "state": "left"}
        with pytest.raises(WebSocketDisconnect) as closed:
            guest.receive_json()
        assert closed.value.code == CLOSE_NO_ROOM


def test_the_phone_limits_default_to_the_values_the_docs_give() -> None:
    settings = get_settings()
    assert (settings.phone_room_hours, settings.phone_idle_minutes) == (6, 30)
    assert (settings.phone_max_rooms, settings.phone_max_rooms_per_address) == (200, 20)
    assert (settings.phone_max_frame_bytes, settings.phone_max_messages_per_second) == (256 * 1024, 100)
    assert (settings.phone_max_bytes_per_second, settings.phone_join_attempts_per_window) == (1024 * 1024, 60)


def test_phone_room_hours_setting_ends_a_room_sooner(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHONE_ROOM_HOURS", "1")
    clock = Clock(monkeypatch)
    with _paired(client) as (host, guest):
        clock.now += 3601  # well under the default six hours
        guest.send_text('{"type":"candidate"}')  # the room is over: not relayed
        assert _heard(host) == {"type": "peer", "state": "left"}
        with pytest.raises(WebSocketDisconnect) as closed:
            guest.receive_json()
        assert closed.value.code == CLOSE_NO_ROOM


def test_phone_idle_minutes_setting_ends_an_empty_room_sooner(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHONE_IDLE_MINUTES", "2")
    clock = Clock(monkeypatch)
    room, player, _ = _open(client)
    clock.now += 121  # well under the default thirty minutes
    assert _refusal(client, PEER.format(room, "player", player)) == CLOSE_NO_ROOM


def test_phone_max_rooms_setting_caps_all_rooms(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHONE_MAX_ROOMS", "3")
    rooms, opened = _open_rooms(monkeypatch, [f"addr:192.0.2.{number}" for number in range(4)])
    assert [rooms.get(room.code) is None for room in opened] == [True, False, False, False]


def test_phone_max_rooms_per_address_setting_sets_the_quota(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHONE_MAX_ROOMS_PER_ADDRESS", "2")
    rooms, opened = _open_rooms(monkeypatch, ["addr:192.0.2.7"] * 3)
    assert [rooms.get(room.code) is None for room in opened] == [True, False, False]


def test_phone_max_frame_bytes_setting_sets_the_frame_limit(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHONE_MAX_FRAME_BYTES", "1024")
    with _paired(client) as (host, guest):
        guest.send_bytes(b"x" * 1025)  # far below the default limit
        guest.send_text('{"type":"candidate"}')  # after the close: never relayed
        assert _heard(host) == {"type": "peer", "state": "left"}
        with pytest.raises(WebSocketDisconnect) as closed:
            guest.receive_json()
        assert closed.value.code == CLOSE_TOO_BIG


def test_phone_max_messages_per_second_setting_sets_the_message_allowance(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PHONE_MAX_MESSAGES_PER_SECOND", "3")
    with _paired(client) as (host, guest):
        for _ in range(
            DEFAULT_PHONE_MAX_MESSAGES_PER_SECOND + 20
        ):  # more than the default allowance, so a stuck setting still ends
            guest.send_text('{"type":"candidate"}')
        assert [_heard(host) for _ in range(3)] == [{"type": "candidate"}] * 3
        assert _heard(host) == {"type": "peer", "state": "left"}
        with pytest.raises(WebSocketDisconnect) as closed:
            guest.receive_json()
        assert closed.value.code == CLOSE_RATE_LIMITED


def test_phone_max_bytes_per_second_setting_sets_the_byte_allowance(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PHONE_MAX_BYTES_PER_SECOND", "500000")
    chunk = b"x" * (200 * 1024)
    with _paired(client) as (host, guest):
        for _ in range(
            DEFAULT_PHONE_MAX_BYTES_PER_SECOND // len(chunk) + 1
        ):  # more than the default allowance, so a stuck setting still ends
            guest.send_bytes(chunk)
        assert [host.receive_bytes() for _ in range(2)] == [chunk] * 2  # a third would pass 500000
        assert _heard(host) == {"type": "peer", "state": "left"}
        with pytest.raises(WebSocketDisconnect) as closed:
            guest.receive_json()
        assert closed.value.code == CLOSE_RATE_LIMITED


def test_phone_join_attempts_setting_sets_the_join_allowance(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHONE_JOIN_ATTEMPTS_PER_WINDOW", "2")
    room, player, _ = _open(client)
    for _ in range(2):
        assert _refusal(client, PEER.format(room, "player", "guess")) == CLOSE_BAD_TOKEN
    assert _refusal(client, PEER.format(room, "player", player)) == CLOSE_RATE_LIMITED


def test_guessing_tokens_is_throttled_per_address(client: TestClient) -> None:
    room, player, _ = _open(client)
    for _ in range(DEFAULT_PHONE_JOIN_ATTEMPTS_PER_WINDOW):
        assert _refusal(client, PEER.format(room, "player", "guess")) == CLOSE_BAD_TOKEN
    assert (
        _refusal(client, PEER.format(room, "player", player)) == CLOSE_RATE_LIMITED
    )  # even the right token waits: the address is over its allowance


ROOMS = "/api/v1/phone/rooms"
KEY = {"X-API-Key": API_KEY}


def _listed(client: TestClient, code: str) -> dict[str, object]:
    """The listing's entry for room ``code``, read with the API key (other tests' rooms may be listed too)."""
    response = client.get(ROOMS, headers=KEY)
    assert response.status_code == 200, response.text
    [entry] = [room for room in response.json()["rooms"] if room["room"] == code]
    return dict(entry)


def test_the_key_lists_an_open_room_with_who_is_in_it(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = Clock(monkeypatch)
    room, player, _ = _open(client)
    clock.now += 90
    with client.websocket_connect(PEER.format(room, "player", player)):
        entry = _listed(client, room)
    assert entry == {
        "room": room,
        "age_seconds": 90,
        "expires_in_seconds": DEFAULT_PHONE_ROOM_HOURS * 3600 - 90,
        "player_connected": True,
        "phone_connected": False,
    }


def test_the_room_listing_never_shows_a_token_or_the_resume_secret(client: TestClient) -> None:
    room, player, phone = _open(client)
    with (
        client.websocket_connect(PEER.format(room, "player", player)) as host,
        client.websocket_connect(PEER.format(room, "phone", phone)) as guest,
    ):
        host.receive_json()
        secret = _resume_secret(guest)
        response = client.get(ROOMS, headers=KEY)
        assert _listed(client, room)["phone_connected"] is True
    for value in (player, phone, secret):
        assert value not in response.text


def test_an_ended_room_is_not_listed(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = Clock(monkeypatch)
    room, _, _ = _open(client)
    clock.now += DEFAULT_PHONE_IDLE_MINUTES * 60 + 1
    assert room not in [entry["room"] for entry in client.get(ROOMS, headers=KEY).json()["rooms"]]


def test_a_guest_cannot_list_the_rooms(client: TestClient) -> None:
    _open(client)
    assert client.get(ROOMS).status_code == 401


def test_a_stall_and_its_recovery_reach_the_phone_and_are_counted_in_the_log(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("INFO", logger="karaoke"), _paired(client) as (host, guest):
        for message in ({"type": "stall"}, {"type": "stall"}, {"type": "recovered"}):
            host.send_json(message)
            assert guest.receive_json() == message
    counted = [record.getMessage() for record in caplog.records if "phone link" in record.getMessage()]
    assert counted == [
        "phone link stalled (stalls in this room: 1, recoveries: 0)",
        "phone link stalled (stalls in this room: 2, recoveries: 0)",
        "phone link recovered (stalls in this room: 2, recoveries: 1)",
    ]
    assert get_rooms().open_rooms()[-1].code not in caplog.text

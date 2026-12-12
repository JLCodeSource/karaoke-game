"""Several phones in one room: a seat each, with its own signalling (real app, no database)."""

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from test_phone import PEER, Clock, _hello, _open, _refusal

from main import app
from phone_routes import CLOSE_BAD_MESSAGE, CLOSE_TAKEN
from players import PlayerInfo
from settings import DEFAULT_PHONE_SEAT_GRACE_SECONDS


def test_two_phones_share_a_room_each_with_its_own_seat(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHONE_MAX_SEATS", "2")
    room, player, phone = _open(client)
    url = PEER.format(room, "phone", phone)
    with (
        client.websocket_connect(PEER.format(room, "player", player)) as host,
        client.websocket_connect(url) as first,
    ):
        one = _hello(first)[1]
        assert host.receive_json()["seat"]["id"] == one
        first.receive_json()  # the player is there
        with client.websocket_connect(url) as second:
            two = _hello(second)[1]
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
        ids = [_hello(first)[1], _hello(second)[1]]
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
        one = _hello(guest)[1]
        host.receive_json()
        guest.receive_json()
        host.send_json({"type": "answer", "sdp": "lost", "seat": "nobody"})
        host.send_json({"type": "answer", "sdp": "found", "seat": one})
        assert guest.receive_json() == {"type": "answer", "sdp": "found"}


class _Accounts:
    """Stands in for the accounts: a signed-in player, by the session cookie "ann", and two who are held back."""

    async def player_for(self, token: str | None) -> PlayerInfo | None:
        return {
            "ann": PlayerInfo("p1", "Ann"),
            "waiting": PlayerInfo("p2", "Wes", pending=True),
            "reset": PlayerInfo("p3", "Rae", must_change_password=True),
        }.get(token or "")


def test_the_first_two_phones_get_a_mic_and_a_third_is_told_they_are_in_use(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PHONE_MAX_SEATS", "3")
    room, _, phone = _open(client)
    url = PEER.format(room, "phone", phone)
    with (
        client.websocket_connect(url) as first,
        client.websocket_connect(url) as second,
        client.websocket_connect(url) as third,
    ):
        seats = [guest.receive_json()["seat"] for guest in (first, second, third)]
        assert [seat["mic"] for seat in seats] == [True, True, False]
        third.send_json({"type": "seat", "mic": True})
        assert third.receive_json() == {"type": "seat", "seat": seats[2], "refused": "mics-full"}
        first.send_json({"type": "seat", "mic": False})
        assert first.receive_json()["seat"]["mic"] is False
        third.send_json({"type": "seat", "mic": True})
        assert third.receive_json() == {"type": "seat", "seat": {**seats[2], "mic": True}}


def test_the_player_hears_of_a_seats_mic_camera_and_guest_name(client: TestClient) -> None:
    room, player, phone = _open(client)
    with (
        client.websocket_connect(PEER.format(room, "player", player)) as host,
        client.websocket_connect(PEER.format(room, "phone", phone)) as guest,
    ):
        seat = guest.receive_json()["seat"]
        assert seat == {"id": seat["id"], "name": "", "account": False, "mic": True, "video": False, "join": ""}
        assert host.receive_json() == {"type": "peer", "state": "joined", "seat": seat}
        guest.receive_json()
        guest.send_json({"type": "seat", "video": True, "name": "  Bob  the   Singer "})
        changed = {**seat, "video": True, "name": "Bob the Singer"}
        assert host.receive_json() == guest.receive_json() == {"type": "seat", "seat": changed}


def test_a_signed_in_phone_sings_under_its_account(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app.state, "accounts", _Accounts(), raising=False)
    room, _, phone = _open(client)
    with client.websocket_connect(PEER.format(room, "phone", phone), headers={"cookie": "karaoke_session=ann"}) as guest:
        seat = guest.receive_json()["seat"]
        assert (seat["name"], seat["account"]) == ("Ann", True)
        guest.send_json({"type": "seat", "name": "Bob"})  # an account's name is not the phone's to change
        assert guest.receive_json()["seat"]["name"] == "Ann"


@pytest.mark.parametrize("who", ["waiting", "reset"])
def test_a_waiting_or_reset_accounts_phone_sings_as_a_guest(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, who: str
) -> None:
    monkeypatch.setattr(app.state, "accounts", _Accounts(), raising=False)
    room, _, phone = _open(client)
    with client.websocket_connect(PEER.format(room, "phone", phone), headers={"cookie": f"karaoke_session={who}"}) as g:
        seat = g.receive_json()["seat"]
        assert (seat["name"], seat["account"]) == ("", False)


@pytest.mark.parametrize("frame", ['{"type":"seat","mic":"yes"}', '{"type":"seat","name":7}'])
def test_a_seat_message_of_the_wrong_shape_closes_the_connection(client: TestClient, frame: str) -> None:
    room, _, phone = _open(client)
    with client.websocket_connect(PEER.format(room, "phone", phone)) as guest:
        guest.receive_json()
        guest.send_text(frame)
        with pytest.raises(WebSocketDisconnect) as closed:
            guest.receive_json()
        assert closed.value.code == CLOSE_BAD_MESSAGE


def test_a_dropped_phones_seat_and_mic_are_held_while_others_join(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHONE_MAX_SEATS", "3")
    clock = Clock(monkeypatch)
    room, _, phone = _open(client)
    url = PEER.format(room, "phone", phone)
    with client.websocket_connect(url) as first, client.websocket_connect(url) as second:
        _hello(second)
        with client.websocket_connect(url) as gone:
            assert gone.receive_json()["seat"]["mic"] is False  # two mics are on already
        first.close()
        assert _refusal(client, url) == CLOSE_TAKEN  # both phones that left still hold their seats
        clock.now += DEFAULT_PHONE_SEAT_GRACE_SECONDS + 1
        with client.websocket_connect(url) as late:  # now a gone phone makes way, and its mic is free
            assert late.receive_json()["seat"]["mic"] is True


def test_a_phone_back_after_its_grace_finds_its_mic_taken(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHONE_MAX_SEATS", "3")
    clock = Clock(monkeypatch)
    room, _, phone = _open(client)
    url = PEER.format(room, "phone", phone)
    with client.websocket_connect(url) as first:
        secret = _hello(first)[0]
    clock.now += DEFAULT_PHONE_SEAT_GRACE_SECONDS + 1
    with client.websocket_connect(url) as second, client.websocket_connect(url) as third:
        assert [second.receive_json()["seat"]["mic"], third.receive_json()["seat"]["mic"]] == [True, True]
        with client.websocket_connect(f"{url}&resume={secret}") as back:
            assert back.receive_json()["seat"]["mic"] is False


def test_a_stalled_stream_is_told_to_the_phone_whose_seat_it_is(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHONE_MAX_SEATS", "2")
    room, player, phone = _open(client)
    url = PEER.format(room, "phone", phone)
    with (
        client.websocket_connect(PEER.format(room, "player", player)) as host,
        client.websocket_connect(url) as first,
    ):
        one = _hello(first)[1]
        host.receive_json()
        first.receive_json()
        with client.websocket_connect(url) as second:
            two = _hello(second)[1]
            host.receive_json()
            second.receive_json()
            host.send_json({"type": "stall", "seat": two})
            host.send_json({"type": "recovered", "seat": one})
            assert second.receive_json() == {"type": "stall"}
            assert first.receive_json() == {"type": "recovered"}


def test_a_player_that_takes_one_call_has_one_seat(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHONE_MAX_SEATS", "2")
    room, player, phone = _open(client)
    url = PEER.format(room, "phone", phone)
    with client.websocket_connect(PEER.format(room, "player", player) + "&seats=1"), client.websocket_connect(url) as first:
        _hello(first)
        assert _refusal(client, url) == CLOSE_TAKEN
    # the next player of the room takes as many as the server allows again (the first phone's seat is still held for it)
    with client.websocket_connect(PEER.format(room, "player", player)), client.websocket_connect(url) as second:
        _hello(second)


def test_two_phones_may_join_a_room_unless_told_otherwise(client: TestClient) -> None:
    room, player, phone = _open(client)
    url = PEER.format(room, "phone", phone)
    with client.websocket_connect(PEER.format(room, "player", player)), client.websocket_connect(url) as first:
        _hello(first)
        with client.websocket_connect(url) as second:
            _hello(second)
            assert _refusal(client, url) == CLOSE_TAKEN


@pytest.mark.parametrize("how", ["duet", "compete"])
def test_a_phone_joins_a_turn_as_a_duet_voice_or_to_compete_and_the_player_hears_it(client: TestClient, how: str) -> None:
    room, player, phone = _open(client)
    with (
        client.websocket_connect(PEER.format(room, "player", player)) as host,
        client.websocket_connect(PEER.format(room, "phone", phone)) as guest,
    ):
        seat = guest.receive_json()["seat"]
        host.receive_json()
        guest.receive_json()
        guest.send_json({"type": "seat", "join": how})
        assert host.receive_json() == guest.receive_json() == {"type": "seat", "seat": {**seat, "join": how}}
        guest.send_json({"type": "seat", "join": ""})  # leaves it again
        assert host.receive_json()["seat"]["join"] == ""


@pytest.mark.parametrize("frame", ['{"type":"seat","join":"both"}', '{"type":"seat","join":3}'])
def test_a_join_of_another_kind_closes_the_connection(client: TestClient, frame: str) -> None:
    room, _, phone = _open(client)
    with client.websocket_connect(PEER.format(room, "phone", phone)) as guest:
        guest.receive_json()
        guest.send_text(frame)
        with pytest.raises(WebSocketDisconnect) as closed:
            guest.receive_json()
        assert closed.value.code == CLOSE_BAD_MESSAGE

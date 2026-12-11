"""The TV's join code with a singer's name on it: it fills in the name and signs nobody in (real app, no database)."""

from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient
from test_phone import _open

CODE = "/api/v1/phone/rooms/{}/join-code"


def test_the_code_opens_the_phone_page_with_the_name_to_fill_in(client: TestClient) -> None:
    room, player, phone = _open(client)
    response = client.post(CODE.format(room), json={"token": player, "singer": "  Ann Lee  "})
    assert response.status_code == 200
    link = urlsplit(response.json()["join_url"])
    assert (link.path, link.query) == ("/phone.html", "")  # all of it in the fragment: no server log sees it
    assert parse_qs(link.fragment) == {"room": [room], "token": [phone], "singer": ["Ann Lee"]}
    assert response.json()["qr_svg"].startswith("<svg")
    assert "set-cookie" not in response.headers  # nobody is signed in by it


def test_only_the_rooms_player_gets_a_code(client: TestClient) -> None:
    room, _, phone = _open(client)
    assert client.post(CODE.format(room), json={"token": phone, "singer": "Ann"}).status_code == 401
    assert client.post(CODE.format("no-such-room"), json={"token": phone, "singer": "Ann"}).status_code == 404


def test_a_code_needs_a_name(client: TestClient) -> None:
    room, player, _ = _open(client)
    assert client.post(CODE.format(room), json={"token": player, "singer": "   "}).status_code == 422

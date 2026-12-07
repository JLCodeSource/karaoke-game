"""Players and queued turns, as the turn tests set them up through the API."""

import secrets

from fastapi.testclient import TestClient

PASSWORD = secrets.token_urlsafe(16)  # a fresh one each run: nothing secret in the source


def as_player(api: TestClient, name: str) -> None:
    """Sign the client in as ``name``: registered the first time, signed in again after that."""
    api.cookies.clear()
    if api.post("/api/v1/players", json={"name": name, "password": PASSWORD}).status_code != 201:
        api.post("/api/v1/sessions", json={"name": name, "password": PASSWORD})


def queue_turn(api: TestClient, song_id: str, singers: list[str]) -> str:
    response = api.post("/api/v1/queue", json={"song_id": song_id, "singers": singers})
    assert response.status_code == 201, response.text
    return str(response.json()["entry_id"])

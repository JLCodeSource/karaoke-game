"""Sign-up approval (karaoke-admin-role; docs/security/hosts.md): with SIGN_UP=approval a new account waits.

Real Postgres. A waiting account can sign in, set up a second factor and delete itself; everything that keeps something
under an account refuses it, and the open routes treat its browser as a guest's.
"""

import asyncio
import uuid

import pytest
from fastapi.testclient import TestClient
from host_api import PASSWORD, OnAccounts, register, turn_on_app

from catalog import Catalog, SongDoc
from db import make_engine, make_sessions
from settings import get_settings

WAITING = "Your account is waiting for an administrator's approval."


@pytest.fixture
def approval(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIGN_UP", "approval")


def sign_up(api: TestClient, name: str = "Ann") -> dict[str, object]:
    created = api.post("/api/v1/players", json={"name": name, "password": PASSWORD})
    assert created.status_code == 201, created.text
    answer: dict[str, object] = created.json()
    return answer


def test_sign_up_is_open_by_default(api: TestClient) -> None:
    assert sign_up(api)["pending"] is False
    assert api.get("/api/v1/me/recordings").status_code != 403


def test_an_unknown_setting_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIGN_UP", "aproval")
    with pytest.raises(ValueError, match="SIGN_UP"):
        get_settings()


@pytest.mark.usefixtures("approval")
def test_a_new_account_waits_for_approval(api: TestClient) -> None:
    assert sign_up(api)["pending"] is True
    assert api.get("/api/v1/me").json()["pending"] is True


@pytest.mark.usefixtures("approval")
@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", "/api/v1/me/performances"), ("GET", "/api/v1/me/recordings"), ("GET", "/api/v1/ratings")],
)
def test_a_waiting_account_keeps_nothing(api: TestClient, method: str, path: str) -> None:
    sign_up(api)
    refused = api.request(method, path)
    assert refused.status_code == 403
    assert refused.json()["detail"] == WAITING


@pytest.mark.usefixtures("approval")
def test_a_waiting_account_can_set_up_a_second_factor_and_delete_itself(api: TestClient) -> None:
    register(api, "Ann")
    app = turn_on_app(api)
    deleted = api.request("DELETE", "/api/v1/me", json={"password": PASSWORD, "code": app.code()})
    assert deleted.status_code == 204, deleted.text


@pytest.mark.usefixtures("approval")
def test_an_approved_account_is_let_in(api: TestClient, accounts: OnAccounts) -> None:
    player_id = str(sign_up(api)["player_id"])
    accounts(lambda a: a.approve(player_id))
    assert api.get("/api/v1/me").json()["pending"] is False
    assert api.get("/api/v1/me/performances").status_code == 200


@pytest.mark.usefixtures("approval")
def test_a_waiting_accounts_turn_is_a_guests(api: TestClient, database_url: str) -> None:
    song_id = str(uuid.uuid4())

    async def add_song() -> None:
        engine = make_engine(database_url)
        await Catalog(make_sessions(engine)).add(song_id, SongDoc(title="Paper Boats"), status="completed")
        await engine.dispose()

    asyncio.run(add_song())
    sign_up(api)
    queued = api.post("/api/v1/queue", json={"song_id": song_id, "singers": ["Ann"]})
    assert queued.status_code == 201, queued.text
    assert queued.json()["has_account"] is False

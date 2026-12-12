"""The Admin page's settings (karaoke-admin-settings). Real Postgres.

Only an administrator changes them, every change is logged, and a stored secret is never sent back or kept in the clear.
"""

import asyncio

import pytest
from fastapi.testclient import TestClient
from host_api import OnAccounts
from sqlalchemy import text
from test_admin_routes import logged, signed_in_admin

from db import make_engine

SETTINGS = "/api/v1/admin/settings"
KEY = f"{SETTINGS}/acoustid-key"
RENAMING = f"{SETTINGS}/renaming"
ACOUSTID = "invented-acoustid-key"


@pytest.fixture(autouse=True)
def clean_settings(monkeypatch: pytest.MonkeyPatch, database_url: str, api: TestClient) -> None:  # noqa: ARG001 - after the app migrated
    monkeypatch.delenv("ACOUSTID_KEY", raising=False)
    monkeypatch.delenv("MUSIC_READ_ONLY", raising=False)
    monkeypatch.setenv("KARAOKE_API_KEY", "an-invented-api-key")
    if asyncio.run(_sql(database_url, "SELECT to_regclass('app_settings')")) != ["(None,)"]:
        asyncio.run(_sql(database_url, "DELETE FROM app_settings"))


async def _sql(database_url: str, statement: str) -> list[str]:
    engine = make_engine(database_url)
    try:
        async with engine.begin() as conn:
            done = await conn.execute(text(statement))
            return [str(row) for row in done] if done.returns_rows else []
    finally:
        await engine.dispose()


def key_state(api: TestClient) -> dict[str, object]:
    answer = api.get(SETTINGS)
    assert answer.status_code == 200, answer.text
    assert ACOUSTID not in answer.text
    state: dict[str, object] = answer.json()["acoustid_key"]
    return state


def test_the_key_is_not_set_until_an_administrator_stores_one(api: TestClient, accounts: OnAccounts) -> None:
    signed_in_admin(api, accounts)
    assert key_state(api) == {"set": False, "source": None}


def test_a_key_from_the_environment_shows_as_set_there(
    api: TestClient, accounts: OnAccounts, monkeypatch: pytest.MonkeyPatch
) -> None:
    signed_in_admin(api, accounts)
    monkeypatch.setenv("ACOUSTID_KEY", ACOUSTID)
    assert key_state(api) == {"set": True, "source": "env"}


def test_a_stored_key_is_encrypted_never_sent_back_and_logged(
    api: TestClient, accounts: OnAccounts, database_url: str
) -> None:
    signed_in_admin(api, accounts)
    assert api.put(KEY, json={"key": f"  {ACOUSTID} "}).status_code == 204
    assert key_state(api) == {"set": True, "source": "app"}
    stored = asyncio.run(_sql(database_url, "SELECT * FROM app_settings"))
    assert len(stored) == 1
    assert ACOUSTID not in stored[0]
    assert logged(api)[-1] == ("Root", "set AcoustID key", None)


def test_removing_the_stored_key_goes_back_to_the_environment(api: TestClient, accounts: OnAccounts) -> None:
    signed_in_admin(api, accounts)
    api.put(KEY, json={"key": ACOUSTID})
    assert api.delete(KEY).status_code == 204
    assert key_state(api) == {"set": False, "source": None}
    assert logged(api)[-1] == ("Root", "remove AcoustID key", None)


def test_a_blank_key_is_refused(api: TestClient, accounts: OnAccounts) -> None:
    signed_in_admin(api, accounts)
    assert api.put(KEY, json={"key": "   "}).status_code == 422
    assert key_state(api) == {"set": False, "source": None}


def renaming(api: TestClient) -> dict[str, object]:
    answer = api.get(SETTINGS)
    assert answer.status_code == 200, answer.text
    state: dict[str, object] = answer.json()["renaming"]
    return state


def test_renaming_files_is_off_until_an_administrator_allows_it(api: TestClient, accounts: OnAccounts) -> None:
    signed_in_admin(api, accounts)
    assert renaming(api) == {"allowed": False, "read_only": False}
    assert api.put(RENAMING, json={"allowed": True}).status_code == 204
    assert renaming(api) == {"allowed": True, "read_only": False}
    assert logged(api)[-1] == ("Root", "allow renaming files", None)
    assert api.put(RENAMING, json={"allowed": False}).status_code == 204
    assert renaming(api) == {"allowed": False, "read_only": False}
    assert logged(api)[-1] == ("Root", "stop renaming files", None)


def test_the_environment_only_sets_how_renaming_starts(
    api: TestClient, accounts: OnAccounts, monkeypatch: pytest.MonkeyPatch
) -> None:
    signed_in_admin(api, accounts)
    monkeypatch.setenv("MUSIC_READ_ONLY", "false")
    assert renaming(api) == {"allowed": True, "read_only": False}
    api.put(RENAMING, json={"allowed": False})
    assert renaming(api) == {"allowed": False, "read_only": False}


def test_a_forced_read_only_mount_is_reported(api: TestClient, accounts: OnAccounts, monkeypatch: pytest.MonkeyPatch) -> None:
    signed_in_admin(api, accounts)
    monkeypatch.setenv("MUSIC_READ_ONLY", "true")
    assert renaming(api) == {"allowed": False, "read_only": True}

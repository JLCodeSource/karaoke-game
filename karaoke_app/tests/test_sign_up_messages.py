"""A refused sign-up says which rule the request broke, in the words the account page shows (real Postgres)."""

import asyncio

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from db import make_engine

OWN = {"Origin": "http://testserver"}


@pytest.fixture
def accounts_database(database_url: str, monkeypatch: pytest.MonkeyPatch) -> str:
    async def empty() -> None:
        engine = make_engine(database_url)
        try:
            async with engine.begin() as conn:
                await conn.execute(text("TRUNCATE players CASCADE"))
        finally:
            await engine.dispose()

    asyncio.run(empty())
    monkeypatch.setenv("DATABASE_URL", database_url)
    return database_url


def sign_up(client: TestClient, name: str, password: str) -> tuple[int, object]:
    answer = client.post("/api/v1/players", json={"name": name, "password": password}, headers=OWN)
    return answer.status_code, answer.json()["detail"]


def test_a_short_password_says_how_long_it_must_be(accounts_database: str, client: TestClient) -> None:
    del accounts_database
    assert sign_up(client, "Ann", "short") == (422, "The password needs at least 10 characters")


def test_a_blank_name_says_a_name_is_needed(accounts_database: str, client: TestClient) -> None:
    del accounts_database
    assert sign_up(client, "   ", "a-long-enough-password") == (422, "A name is needed")

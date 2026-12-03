"""A throwaway Postgres database for tests: created, migrated with Alembic, and dropped afterwards.

The server is started for the run (with shared/testing/servers.py's helpers), or TEST_DATABASE_URL's when that is set.
"""

import asyncio
import os
import uuid
from collections.abc import AsyncIterator, Iterator

import asyncpg
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.engine import make_url

from catalog import Catalog
from db import make_engine, make_sessions, upgrade
from shared.testing.servers import Spec, served

POSTGRES_IMAGE = "postgres:18-alpine"


@pytest.fixture(scope="session")
def postgres_admin_url() -> Iterator[str]:
    if url := os.getenv("TEST_DATABASE_URL"):
        yield url
        return

    def build(port: int) -> Spec[str]:
        def ready() -> bool:  # TCP only answers once the image's init step has finished and the real server is up
            async def connect() -> None:
                conn = await asyncpg.connect(f"postgresql://test:test@127.0.0.1:{port}/postgres", timeout=2)
                await conn.close()

            try:
                asyncio.run(connect())
            except asyncpg.PostgresError:  # still starting up
                return False
            return True

        args = ["-p", f"127.0.0.1:{port}:5432", "-e", "POSTGRES_USER=test", "-e", "POSTGRES_PASSWORD=test", POSTGRES_IMAGE]
        return Spec(args, ready, f"postgresql+asyncpg://test:test@127.0.0.1:{port}/postgres", ("/var/lib/postgresql",))

    with served("postgres", build) as url:
        yield url


def _plain(url: str) -> str:
    return make_url(url).set(drivername="postgresql").render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def database_url(postgres_admin_url: str) -> Iterator[str]:
    admin = postgres_admin_url
    name = f"catalog_test_{uuid.uuid4().hex[:12]}"

    async def run(sql: str) -> None:
        conn = await asyncpg.connect(_plain(admin))
        try:
            await conn.execute(sql)
        finally:
            await conn.close()

    asyncio.run(run(f'CREATE DATABASE "{name}"'))
    url = make_url(admin).set(database=name).render_as_string(hide_password=False)
    upgrade(url)
    yield url
    asyncio.run(run(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


@pytest_asyncio.fixture
async def catalog(database_url: str) -> AsyncIterator[Catalog]:
    engine = make_engine(database_url)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE songs CASCADE"))  # and the queue turns that refer to them
    yield Catalog(make_sessions(engine))
    await engine.dispose()

"""Empty tables on the test Postgres between tests (each test file's fixtures start from none)."""

import asyncio

from sqlalchemy import text

from db import make_engine


def wipe_tables(database_url: str, tables: str) -> None:
    """TRUNCATE the comma-separated tables (and what refers to them), on a short-lived engine."""

    async def run() -> None:
        engine = make_engine(database_url)
        async with engine.begin() as conn:
            await conn.execute(text(f"TRUNCATE {tables} CASCADE"))
        await engine.dispose()

    asyncio.run(run())

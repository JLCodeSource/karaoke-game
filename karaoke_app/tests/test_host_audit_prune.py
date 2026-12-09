"""The host audit log is trimmed (karaoke-security-host-audit-prune; docs/security/hosts.md). Real Postgres."""

import asyncio
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from db import make_engine, make_sessions
from host_audit import API_KEY_ACTOR, HostAudit, HostAuditPruner
from settings import DEFAULT_HOST_AUDIT_KEEP_DAYS, DEFAULT_HOST_AUDIT_KEEP_GRANTS_DAYS, get_settings

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def sessions(database_url: str) -> AsyncIterator[async_sessionmaker]:  # type: ignore[type-arg]
    engine = make_engine(database_url)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE host_actions"))
    yield make_sessions(engine)
    await engine.dispose()


async def age(sessions: async_sessionmaker, action: str, days: int) -> None:  # type: ignore[type-arg]
    async with sessions() as session, session.begin():
        await session.execute(
            text("UPDATE host_actions SET at = now() - make_interval(days => :d) WHERE action = :a"), {"d": days, "a": action}
        )


async def actions(audit: HostAudit) -> set[str]:
    return {row.action for row in await audit.recent()}


async def test_route_changes_older_than_the_keep_time_go_and_the_rest_stay(sessions: async_sessionmaker) -> None:  # type: ignore[type-arg]
    audit = HostAudit(sessions)
    for name in ("DELETE /old", "DELETE /middling", "DELETE /new"):
        await audit.record(API_KEY_ACTOR, name)
    await age(sessions, "DELETE /old", 200)
    await age(sessions, "DELETE /middling", 100)
    assert await audit.prune(route_days=180, grant_days=720) == 1
    assert await actions(audit) == {"DELETE /middling", "DELETE /new"}


async def test_grants_and_revokes_are_kept_longer_than_route_changes(sessions: async_sessionmaker) -> None:  # type: ignore[type-arg]
    audit = HostAudit(sessions)
    for name in ("grant host", "revoke host", "POST /x"):
        await audit.record(API_KEY_ACTOR, name, "someone")
        await age(sessions, name, 400)
    assert await audit.prune(route_days=180, grant_days=720) == 1
    assert await actions(audit) == {"grant host", "revoke host"}
    await age(sessions, "grant host", 800)
    assert await audit.prune(route_days=180, grant_days=720) == 1
    assert await actions(audit) == {"revoke host"}


async def test_zero_days_keeps_everything(sessions: async_sessionmaker) -> None:  # type: ignore[type-arg]
    audit = HostAudit(sessions)
    await audit.record(API_KEY_ACTOR, "DELETE /old")
    await age(sessions, "DELETE /old", 5000)
    assert await audit.prune(route_days=0, grant_days=0) == 0
    assert await actions(audit) == {"DELETE /old"}


async def test_the_pruner_trims_at_start_and_again_every_interval(sessions: async_sessionmaker) -> None:  # type: ignore[type-arg]
    audit = HostAudit(sessions)
    await audit.record(API_KEY_ACTOR, "DELETE /first")
    await age(sessions, "DELETE /first", 200)
    pruner = HostAuditPruner(audit, route_days=180, grant_days=720, interval_seconds=0.05)
    pruner.start()
    try:
        for _ in range(100):
            if not await actions(audit):
                break
            await asyncio.sleep(0.02)
        assert await actions(audit) == set(), "trimmed at start"
        await audit.record(API_KEY_ACTOR, "DELETE /second")
        await age(sessions, "DELETE /second", 200)
        for _ in range(100):
            if not await actions(audit):
                break
            await asyncio.sleep(0.02)
        assert await actions(audit) == set(), "and trimmed again later"
    finally:
        await pruner.stop()


async def test_a_failing_prune_does_not_stop_the_pruner(sessions: async_sessionmaker) -> None:  # type: ignore[type-arg]
    audit = HostAudit(sessions)
    calls = []

    async def broken(*, route_days: float, grant_days: float) -> int:
        calls.append((route_days, grant_days))
        message = "database away"
        raise OSError(message)

    audit.prune = broken  # type: ignore[method-assign]
    pruner = HostAuditPruner(audit, route_days=1, grant_days=2, interval_seconds=0.02)
    pruner.start()
    await asyncio.sleep(0.2)
    await pruner.stop()
    assert len(calls) > 1


def test_the_defaults_are_half_a_year_for_routes_and_longer_for_grants() -> None:
    assert (DEFAULT_HOST_AUDIT_KEEP_DAYS, DEFAULT_HOST_AUDIT_KEEP_GRANTS_DAYS) == (180, 720)
    settings = get_settings()
    assert settings.host_audit_keep_days == DEFAULT_HOST_AUDIT_KEEP_DAYS
    assert settings.host_audit_keep_grants_days == DEFAULT_HOST_AUDIT_KEEP_GRANTS_DAYS

"""The audit log of host actions: who changed what, and when (docs/security/hosts.md).

A row is written for every change made through a managing route (by a host or the API key) and for each host granted
or revoked. Reads are not logged. The actor's name is copied in, so the log still reads right after a rename or after
the account is deleted (its id is then cleared).
"""

import asyncio
import contextlib
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from fastapi import Request
from sqlalchemy import DateTime, ForeignKey, Index, String, Text, delete, func, select
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from catalog import Base
from players import MAX_NAME, Accounts, PlayerInfo
from shared.utils.logger import logger

MAX_LISTED = 500
ACCOUNT_ACTIONS = (  # changes to accounts and to who may do what
    "grant host",
    "revoke host",
    "promote admin",
    "demote admin",
    "approve account",
    "refuse account",
    "disable account",
    "enable account",
    "delete account",
    "remove second factor",
    "reset password",
)  # kept longer than the route changes


class HostAction(Base):
    __tablename__ = "host_actions"
    __table_args__ = (Index("ix_host_actions_at", "at"),)

    action_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    actor: Mapped[str] = mapped_column(String(MAX_NAME))
    actor_player_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("players.player_id", ondelete="SET NULL")
    )
    action: Mapped[str] = mapped_column(Text)
    target: Mapped[str | None] = mapped_column(Text)


@dataclass(frozen=True)
class Actor:
    """Who passed the host guard: a host (with their player id) or the API key (no player)."""

    name: str
    player_id: str | None = None


API_KEY_ACTOR = Actor("API key")


@dataclass(frozen=True)
class LoggedAction:
    at: datetime
    actor: str
    action: str
    target: str | None


class HostAudit:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.sessions = sessions

    async def record(self, actor: Actor, action: str, target: str | None = None) -> None:
        row = HostAction(
            action_id=uuid.uuid4(),
            actor=actor.name,
            actor_player_id=uuid.UUID(actor.player_id) if actor.player_id else None,
            action=action,
            target=target,
        )
        async with self.sessions() as session, session.begin():
            session.add(row)

    async def recent(self, limit: int = MAX_LISTED) -> list[LoggedAction]:
        """The newest actions first."""
        query = select(HostAction).order_by(HostAction.at.desc()).limit(min(limit, MAX_LISTED))
        async with self.sessions() as session:
            rows = (await session.execute(query)).scalars()
            return [LoggedAction(r.at, r.actor, r.action, r.target) for r in rows]

    @staticmethod
    async def _delete_older(session: AsyncSession, actions: tuple[str, ...], days: float, *, listed: bool) -> int:
        """Delete the rows of ``actions`` (``listed``), or all the others, older than ``days``; how many went."""
        kind = HostAction.action.in_(actions) if listed else HostAction.action.not_in(actions)
        result = await session.execute(delete(HostAction).where(kind, HostAction.at < func.now() - timedelta(days=days)))
        return int(result.rowcount or 0)  # type: ignore[attr-defined]

    async def prune(self, *, route_days: float, grant_days: float) -> int:
        """Delete route-change rows older than ``route_days`` and grant/revoke rows older than ``grant_days``.

        Returns the number deleted. A keep time of 0 (or less) keeps that kind of row for ever.
        """
        removed = 0
        async with self.sessions() as session, session.begin():
            if grant_days > 0:
                removed += await self._delete_older(session, ACCOUNT_ACTIONS, grant_days, listed=True)
            if route_days > 0:
                removed += await self._delete_older(session, ACCOUNT_ACTIONS, route_days, listed=False)
        return removed


class HostAuditPruner:
    """Background task that trims the log at start-up and then every ``interval_seconds``."""

    def __init__(self, audit: HostAudit, *, route_days: float, grant_days: float, interval_seconds: float = 86400.0) -> None:
        self.audit = audit
        self.route_days = route_days
        self.grant_days = grant_days
        self.interval_seconds = interval_seconds
        self._task: asyncio.Task[None] | None = None

    async def run(self) -> None:
        while True:
            try:
                removed = await self.audit.prune(route_days=self.route_days, grant_days=self.grant_days)
                if removed:
                    logger.info("Host audit log: removed %d old rows", removed)
            except asyncio.CancelledError:
                raise
            except Exception:  # a database that is away must not stop the app; the next round tries again
                logger.exception("Host audit log: pruning failed")
            await asyncio.sleep(self.interval_seconds)

    def start(self) -> None:
        self._task = asyncio.create_task(self.run())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task


async def log_host_action(audit: HostAudit | None, actor: Actor, action: str, target: str | None = None) -> None:
    """Record the action, unless the app runs without a database (then there is no log, and no host either)."""
    if audit is not None:
        await audit.record(actor, action, target)


async def log_route_change(audit: HostAudit | None, actor: Actor, request: Request) -> None:
    """Record a change made through a route as "<METHOD> <path>" (no body: nothing secret goes in the log)."""
    await log_host_action(audit, actor, f"{request.method} {request.url.path}")


async def grant_host(accounts: Accounts, audit: HostAudit | None, actor: Actor, name: str) -> PlayerInfo:
    """Make the named player a host and log it. Raises UnknownPlayerError or SecondFactorNeededError."""
    host = await accounts.make_host(name)
    await log_host_action(audit, actor, "grant host", host.name)
    return host


async def revoke_host(accounts: Accounts, audit: HostAudit | None, actor: Actor, player_id: str) -> PlayerInfo | None:
    """End the player's host role and log it: the former host, or None when they were not one (nothing logged)."""
    former = await accounts.revoke_host(player_id)
    if former is not None:
        await log_host_action(audit, actor, "revoke host", former.name)
    return former

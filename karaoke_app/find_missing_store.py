"""The find-missing runs in Postgres: one row per run and one per lookup, so a run survives a restart."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy import (
    BigInteger,
    ColumnElement,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    String,
    Update,
    func,
    insert,
    select,
    text,
    update,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from catalog import Base
from find_missing import Item, Kind, Lookup, Target

RunState = Literal["running", "cancelled", "done"]
ItemState = Literal["pending", "found", "not_found", "failed"]
Outcome = Literal["found", "not_found", "failed"]


class RunInProgressError(Exception):
    """A run is already going."""


@dataclass(frozen=True)
class Progress:
    run_id: int
    state: RunState
    queued: int
    found: int
    not_found: int
    failed: int
    paused_until: datetime | None

    @property
    def done(self) -> int:
        return self.found + self.not_found + self.failed

    @property
    def remaining(self) -> int:
        return self.queued - self.done


class RunRow(Base):
    __tablename__ = "find_missing_runs"
    __table_args__ = (Index("uq_find_missing_running", "state", unique=True, postgresql_where=text("state = 'running'")),)

    run_id: Mapped[int] = mapped_column(Integer, Identity(), primary_key=True)
    state: Mapped[RunState] = mapped_column(String(16), server_default="running")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    paused_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ItemRow(Base):
    __tablename__ = "find_missing_items"
    __table_args__ = (Index("ix_find_missing_items_run", "run_id", "state", "item_id"),)

    item_id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("find_missing_runs.run_id", ondelete="CASCADE"))
    target: Mapped[Target] = mapped_column(String(8))
    target_id: Mapped[str] = mapped_column(String(64))
    kind: Mapped[Kind] = mapped_column(String(8))
    state: Mapped[ItemState] = mapped_column(String(16), server_default="pending")
    attempts: Mapped[int] = mapped_column(Integer, server_default="0")
    not_before: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


def _pending(run_id: int) -> ColumnElement[bool]:
    return (ItemRow.run_id == run_id) & (ItemRow.state == "pending")


class RunStore:
    """One short session per call. Only one run is "running" at a time (a unique index says so)."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.sessions = sessions

    async def create(self, lookups: list[Lookup]) -> int:
        """A new running run with these lookups; ``RunInProgressError`` while another is going."""
        try:
            async with self.sessions() as session, session.begin():
                run = RunRow()
                session.add(run)
                await session.flush()
                if lookups:
                    rows = [
                        {"run_id": run.run_id, "target": x.target, "target_id": x.target_id, "kind": x.kind} for x in lookups
                    ]
                    await session.execute(insert(ItemRow), rows)
        except IntegrityError as err:
            raise RunInProgressError from err
        return run.run_id

    async def latest(self) -> Progress | None:
        """The newest run and its counts, or None when there never was one."""
        async with self.sessions() as session:
            run = (await session.execute(select(RunRow).order_by(RunRow.run_id.desc()).limit(1))).scalar_one_or_none()
            if run is None:
                return None
            query = select(ItemRow.state, func.count()).where(ItemRow.run_id == run.run_id).group_by(ItemRow.state)
            counts: dict[str, int] = dict((await session.execute(query)).tuples().all())
        return Progress(
            run_id=run.run_id,
            state=run.state,
            queued=sum(counts.values()),
            found=counts.get("found", 0),
            not_found=counts.get("not_found", 0),
            failed=counts.get("failed", 0),
            paused_until=run.paused_until,
        )

    async def active(self) -> int | None:
        async with self.sessions() as session:
            return (await session.execute(select(RunRow.run_id).where(RunRow.state == "running"))).scalar_one_or_none()

    async def is_running(self, run_id: int) -> bool:
        return await self.active() == run_id

    async def total(self, run_id: int) -> int:
        async with self.sessions() as session:
            return (await session.execute(select(func.count()).where(ItemRow.run_id == run_id))).scalar_one()

    async def next_due(self, run_id: int, now: datetime) -> Item | None:
        """The first pending lookup whose time has come."""
        due = ItemRow.not_before.is_(None) | (ItemRow.not_before <= now)
        query = select(ItemRow).where(_pending(run_id), due).order_by(ItemRow.item_id).limit(1)
        async with self.sessions() as session:
            row = (await session.execute(query)).scalar_one_or_none()
        return Item(row.item_id, Lookup(row.target, row.target_id, row.kind), row.attempts) if row else None

    async def next_wait(self, run_id: int) -> datetime | None:
        """When the next pending lookup may be tried (a past time when one is due now); None when none is left."""
        query = select(func.min(func.coalesce(ItemRow.not_before, func.to_timestamp(0)))).where(_pending(run_id))
        async with self.sessions() as session:
            return (await session.execute(query)).scalar_one()

    async def record(self, item_id: int, outcome: Outcome) -> None:
        await self._write(update(ItemRow).where(ItemRow.item_id == item_id).values(state=outcome))

    async def retry(self, item_id: int, not_before: datetime) -> None:
        statement = update(ItemRow).where(ItemRow.item_id == item_id)
        await self._write(statement.values(attempts=ItemRow.attempts + 1, not_before=not_before))

    async def hold(self, run_id: int, kinds: Sequence[str], until: datetime) -> None:
        """No lookup of these kinds before ``until``."""
        statement = update(ItemRow).where(_pending(run_id), ItemRow.kind.in_(kinds))
        await self._write(statement.values(not_before=func.greatest(ItemRow.not_before, until)))

    async def set_pause(self, run_id: int, until: datetime | None) -> None:
        await self._write(update(RunRow).where(RunRow.run_id == run_id).values(paused_until=until))

    async def finish(self, run_id: int) -> None:
        await self._write(update(RunRow).where(RunRow.run_id == run_id).values(state="done", paused_until=None))

    async def cancel(self, run_id: int) -> bool:
        """Stop a running run; False when it is not running."""
        statement = update(RunRow).where(RunRow.run_id == run_id, RunRow.state == "running")
        return bool(await self._write(statement.values(state="cancelled", paused_until=None)))

    async def resume(self, run_id: int) -> bool:
        """Carry on with what a run has left, its failed lookups included; False when there is nothing to do."""
        try:
            async with self.sessions() as session, session.begin():
                left = select(func.count()).where(ItemRow.run_id == run_id, ItemRow.state.in_(("pending", "failed")))
                if not (await session.execute(left)).scalar_one():
                    return False
                again = update(ItemRow).where(ItemRow.run_id == run_id, ItemRow.state == "failed")
                await session.execute(again.values(state="pending", attempts=0))
                await session.execute(update(ItemRow).where(_pending(run_id)).values(not_before=None))
                changed = update(RunRow).where(RunRow.run_id == run_id, RunRow.state != "running").values(state="running")
                return bool((await session.execute(changed)).rowcount)  # type: ignore[attr-defined]
        except IntegrityError as err:
            raise RunInProgressError from err

    async def _write(self, statement: Update) -> int:
        """Run one update in its own transaction; how many rows it changed."""
        async with self.sessions() as session, session.begin():
            result = await session.execute(statement)
            return int(result.rowcount)  # type: ignore[attr-defined]

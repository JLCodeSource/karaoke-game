"""The find-missing runs in Postgres: one row per run and one per lookup, so a run survives a restart."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from find_missing import Lookup

RunState = Literal["running", "cancelled", "done"]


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


class RunStore:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.sessions = sessions

    async def create(self, lookups: list[Lookup]) -> int:
        del lookups
        return 0

    async def latest(self) -> Progress | None:
        return None

    async def active(self) -> int | None:
        return None

    async def cancel(self, run_id: int) -> bool:
        del run_id
        return False

    async def resume(self, run_id: int) -> bool:
        del run_id
        return False

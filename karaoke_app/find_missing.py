"""The "find what's missing" job: one lookup after another, in batches, retried when a service fails."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Literal

from lookups import LookupFailedError
from shared.utils.logger import logger

if TYPE_CHECKING:
    from find_missing_store import RunStore

Kind = Literal["name", "lyrics", "words", "cover"]
Target = Literal["file", "song"]
BATCH_OVER = 100  # more lookups than this run in batches
MAX_ATTEMPTS = 5  # a lookup that fails this often is given up on (resuming the run tries it again)
FIRST_BACKOFF = 60.0  # seconds before the first retry; each later one waits twice as long
MAX_BACKOFF = 3600.0
SERVICE: dict[Kind, str] = {"name": "acoustid", "lyrics": "lrclib", "words": "lrclib", "cover": "musicbrainz"}


@dataclass(frozen=True)
class Lookup:
    target: Target
    target_id: str
    kind: Kind


@dataclass(frozen=True)
class Item:
    """One lookup of a run, as the store holds it."""

    item_id: int
    lookup: Lookup
    attempts: int


Perform = Callable[[Lookup], Awaitable[bool]]  # True: found


def same_service(kind: Kind) -> list[Kind]:
    """The kinds of lookup that ask the service ``kind`` does: when it throttles, all of them wait."""
    return [other for other, service in SERVICE.items() if service == SERVICE[kind]]


def log_failure(what: str, err: Exception) -> None:
    """Log that something failed by its type alone: a message or traceback can name a song, and the logs carry none."""
    logger.error("find missing: %s failed (%s)", what, type(err).__name__)


def utc_now() -> datetime:
    return datetime.now(UTC)


class Runner:
    def __init__(
        self,
        store: "RunStore",
        perform: Perform,
        *,
        batch_size: int,
        pause: float,
        clock: Callable[[], datetime] = utc_now,
        sleep: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        self.store, self.perform = store, perform
        self.batch_size, self.pause, self.clock, self.sleep = batch_size, pause, clock, sleep

    async def run(self, run_id: int) -> None:
        """Do the run's lookups until none is left or it is cancelled."""
        batched = await self.store.total(run_id) > BATCH_OVER
        in_batch = 0
        while await self.store.is_running(run_id):
            item = await self.store.next_due(run_id, self.clock())
            if item is None:
                due = await self.store.next_wait(run_id)
                if due is None:
                    await self.store.finish(run_id)
                    break
                await self._sleep(max(0.0, (due - self.clock()).total_seconds()))
                continue
            await self._do(run_id, item)
            in_batch += 1
            if batched and in_batch >= self.batch_size and await self.store.next_wait(run_id) is not None:
                in_batch = 0
                await self.store.set_pause(run_id, self.clock() + timedelta(seconds=self.pause))
                await self._sleep(self.pause)
                await self.store.set_pause(run_id, None)

    async def _sleep(self, seconds: float) -> None:
        await (self.sleep or asyncio.sleep)(seconds)

    async def _do(self, run_id: int, item: Item) -> None:
        """One lookup: found, not found, to be retried, or failed."""
        try:
            found = await self.perform(item.lookup)
        except LookupFailedError as err:
            await self._failed(run_id, item, throttled=err.throttled)
        except Exception as err:  # noqa: BLE001 - one lookup's trouble must not stop the rest
            log_failure(f"a {item.lookup.kind} lookup", err)
            await self.store.record(item.item_id, "failed")
        else:
            await self.store.record(item.item_id, "found" if found else "not_found")

    async def _failed(self, run_id: int, item: Item, *, throttled: bool) -> None:
        if item.attempts + 1 >= MAX_ATTEMPTS:
            await self.store.record(item.item_id, "failed")
            return
        until = self.clock() + timedelta(seconds=min(FIRST_BACKOFF * 2**item.attempts, MAX_BACKOFF))
        await self.store.retry(item.item_id, until)
        if throttled:
            await self.store.hold(run_id, same_service(item.lookup.kind), until)

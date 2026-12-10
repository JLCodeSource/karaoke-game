"""The "find what's missing" job: one lookup after another, in batches, retried when a service fails."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from find_missing_store import RunStore

Kind = Literal["name", "lyrics", "words", "cover"]
Target = Literal["file", "song"]
BATCH_OVER = 100  # more lookups than this run in batches
MAX_ATTEMPTS = 5


@dataclass(frozen=True)
class Lookup:
    target: Target
    target_id: str
    kind: Kind


Perform = Callable[[Lookup], Awaitable[bool]]  # True: found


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
        del run_id

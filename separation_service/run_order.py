"""The order separations run in: one at a time, a song's first run before any later run of another option."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager


class RunOrder:
    """Lets one separation run at a time. A waiting first run always goes next; later runs wait until none does."""

    def __init__(self) -> None:
        self._changed = asyncio.Condition()
        self._running = False
        self._first_waiting = 0

    @asynccontextmanager
    async def turn(self, *, later: bool) -> AsyncIterator[None]:
        async with self._changed:
            if later:
                await self._changed.wait_for(lambda: not self._running and self._first_waiting == 0)
            else:
                self._first_waiting += 1
                await self._changed.wait_for(lambda: not self._running)
                self._first_waiting -= 1
            self._running = True
        try:
            yield
        finally:
            async with self._changed:
                self._running = False
                self._changed.notify_all()

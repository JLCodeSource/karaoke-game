"""Records the stage state carried by separator and melody events, and the background consumer that feeds it."""

import asyncio
import contextlib
import json
from typing import Any

from catalog import CatalogStore
from difficulty import rate_song
from models import StageState
from shared.config import MELODY_EVENTS_TOPIC, SEPARATED_EVENTS_TOPIC
from shared.utils.logger import logger
from status import compute_status, read_recorded
from store import SongStore

TOPIC_STAGE = {SEPARATED_EVENTS_TOPIC: "separation", MELODY_EVENTS_TOPIC: "melody"}
EVENT_STATE: dict[str, StageState] = {
    "pending": "pending",
    "processing": "processing",
    "complete": "complete",
    "error": "error",
}


async def record_event(
    store: SongStore,
    topic: str,
    event: dict[str, Any],
    catalog: CatalogStore | None = None,
    stages: dict[str, str] = TOPIC_STAGE,
) -> bool:
    """Persist the stage state carried by a separator or melody event. Returns False for events we ignore."""
    stage = stages.get(topic)
    song_id = event.get("song_id")
    state = EVENT_STATE.get(str(event.get("status")))
    if not stage or not isinstance(song_id, str) or state is None:
        return False
    if await store.get_song(song_id) is None:
        return False  # not a song of this game instance
    recorded = await read_recorded(store, song_id)
    recorded["stages"][stage] = state
    recorded["error"] = event.get("error") if state == "error" else recorded.get("error")
    await store.storage.put_bytes(
        store.settings.source_bucket, store.status_key(song_id), json.dumps(recorded).encode(), content_type="application/json"
    )
    if catalog is not None:
        current = await compute_status(store, song_id)
        if current is not None:
            await catalog.set_status(song_id, current.status)
        if stage == "melody" and state == "complete":
            await rate_song(store, catalog, song_id)
    return True


def unwrap(message: dict[str, Any]) -> dict[str, Any] | None:
    """Messages travel as {"content": "<json>", ...} (shared/utils/redpanda.py)."""
    value = message.get("value")
    if not isinstance(value, dict) or "content" not in value:
        return None
    content = value["content"]
    try:
        data = json.loads(content) if isinstance(content, str) else content
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


class StatusTracker:
    """Background consumer of the separator and melody event topics that keeps ``{id}.status.json`` current."""

    def __init__(
        self,
        store: SongStore,
        client: Any,
        group_id: str = "karaoke-app-status",
        catalog: CatalogStore | None = None,
        stages: dict[str, str] = TOPIC_STAGE,  # topic -> stage; tests use topics of their own
    ) -> None:
        self.store = store
        self.stages = stages
        self.catalog = catalog
        self.client = client
        self.group_id = group_id
        self._task: asyncio.Task[None] | None = None

    async def handle(self, message: dict[str, Any]) -> None:
        event = unwrap(message)
        if event is not None:
            await record_event(self.store, str(message.get("topic")), event, self.catalog, self.stages)

    async def run(self) -> None:
        delay = 1.0
        while True:
            try:
                await self.client.connect()
                await self.client.subscribe(list(self.stages), self.group_id)
                delay = 1.0
                while True:
                    for message in await self.client.poll_messages(timeout_ms=1000):
                        await self.handle(message)
                    await asyncio.sleep(0.1)
            except asyncio.CancelledError:
                raise
            except Exception as err:  # keep the API up when the broker is away; retry with backoff
                logger.warning(f"Status tracker lost its connection ({err}); retrying in {delay:.0f}s")
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30.0)

    def start(self) -> None:
        self._task = asyncio.create_task(self.run())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

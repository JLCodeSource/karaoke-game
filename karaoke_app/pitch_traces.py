"""Pitch debug traces: what the pitch detector saw, frame by frame, during one run (``?debug=pitch`` on the player).

Objects in the private pitch-traces bucket (only the API reads it, and only for the coordinator's API key):

==========================  ==================================================================================
``{id}.trace.json``         the trace as the page sent it (``PitchTrace``): a column list and one row per frame
``{id}.info.json``          ``TraceInfo``: when it arrived, its size, how many frames, which sources made them
==========================  ==================================================================================

The info goes last: a trace without info does not exist.
"""

import time
import uuid
from collections.abc import Callable

from pydantic import BaseModel, ConfigDict, model_validator

from store import ObjectStorage, list_names

#: The columns of every row, in order. The page writes them, the replay helper (frontend/js/pitch-trace.ts) reads them.
FIELDS = [
    "t",  # ms since the trace began
    "source",  # "phone", "laptop" or "fake": where the sound came from
    "detector",  # "mpm" (the worklet's)
    "hz",  # the detector's raw frequency, null when unvoiced
    "clarity",
    "rms",
    "voiced",
    "smoothed_hz",  # the frequency the scorer and trail were given, null when dropped
    "shown_midi",  # the pitch drawn on the trail (folded into the target's octave), null when none
    "target_midi",  # the note being sung at that moment, null between notes
    "song_time",  # seconds into the song
]
SOURCE_COLUMN = FIELDS.index("source")
DEFAULT_MAX_COUNT = 200  # traces kept; saving another drops the oldest
DEFAULT_MAX_AGE_S = 7 * 24 * 3600.0  # a week


class PitchTrace(BaseModel):
    model_config = ConfigDict(extra="allow")

    version: int
    started_at: str
    fields: list[str]
    rows: list[list[str | float | bool | None]]

    @model_validator(mode="after")
    def _rows_match_fields(self) -> "PitchTrace":
        if self.fields != FIELDS:
            msg = f"fields must be {FIELDS}"
            raise ValueError(msg)
        if any(len(row) != len(FIELDS) for row in self.rows):
            msg = "every row needs one value per field"
            raise ValueError(msg)
        return self


class TraceInfo(BaseModel):
    trace_id: str
    created_at: float
    size: int
    frames: int
    sources: list[str]
    started_at: str


class PitchTraceStore:
    def __init__(
        self,
        storage: ObjectStorage,
        bucket: str,
        *,
        max_count: int = DEFAULT_MAX_COUNT,
        max_age_s: float = DEFAULT_MAX_AGE_S,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.storage = storage
        self.bucket = bucket
        self.max_count = max_count
        self.max_age_s = max_age_s
        self.clock = clock

    @staticmethod
    def trace_key(trace_id: str) -> str:
        return f"{trace_id}.trace.json"

    @staticmethod
    def info_key(trace_id: str) -> str:
        return f"{trace_id}.info.json"

    async def save(self, body: bytes, trace: PitchTrace) -> TraceInfo:
        sources = sorted({str(row[SOURCE_COLUMN]) for row in trace.rows})
        info = TraceInfo(
            trace_id=uuid.uuid4().hex,
            created_at=self.clock(),
            size=len(body),
            frames=len(trace.rows),
            sources=sources,
            started_at=trace.started_at,
        )
        await self.storage.put_bytes(self.bucket, self.trace_key(info.trace_id), body, content_type="application/json")
        await self.storage.put_bytes(
            self.bucket, self.info_key(info.trace_id), info.model_dump_json().encode(), content_type="application/json"
        )
        await self._prune()
        return info

    async def get(self, trace_id: str) -> bytes | None:
        if not trace_id.isalnum() or not await self.storage.object_exists(self.bucket, self.info_key(trace_id)):
            return None
        return await self.storage.get_object(self.bucket, self.trace_key(trace_id))

    async def delete(self, trace_id: str) -> bool:
        """Remove a trace and its info; False when there is no such trace."""
        if not trace_id.isalnum() or not await self.storage.object_exists(self.bucket, self.info_key(trace_id)):
            return False
        await self.storage.delete_object(self.bucket, self.info_key(trace_id))
        await self.storage.delete_object(self.bucket, self.trace_key(trace_id))
        return True

    async def _prune(self) -> None:
        """Drop traces beyond the count cap (the oldest) and any older than the age cap."""
        newest_first = await self.list()
        too_old = self.clock() - self.max_age_s
        stale_ones = newest_first[self.max_count :] + [i for i in newest_first[: self.max_count] if i.created_at < too_old]
        for stale in stale_ones:
            await self.storage.delete_object(self.bucket, self.info_key(stale.trace_id))
            await self.storage.delete_object(self.bucket, self.trace_key(stale.trace_id))

    async def list(self) -> list[TraceInfo]:
        """Every trace, newest first."""
        found = [
            TraceInfo.model_validate_json(await self.storage.get_object(self.bucket, name))
            for name in await list_names(self.storage, self.bucket)
            if name and name.endswith(".info.json")
        ]
        return sorted(found, key=lambda i: i.created_at, reverse=True)

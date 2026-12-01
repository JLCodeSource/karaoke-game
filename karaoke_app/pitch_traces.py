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

from ids import is_hex_id
from settings import DEFAULT_MAX_AGE_DAYS, DEFAULT_MAX_COUNT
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
    player_id: str | None = None  # whose it is; None for a trace saved before owners were kept (the API key only)


class PitchTraceStore:
    def __init__(
        self,
        storage: ObjectStorage,
        bucket: str,
        *,
        max_count: int = DEFAULT_MAX_COUNT,
        max_age_days: float = DEFAULT_MAX_AGE_DAYS,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.storage = storage
        self.bucket = bucket
        self.max_count = max_count
        self.max_age_s = max_age_days * 24 * 3600
        self.clock = clock

    @staticmethod
    def trace_key(trace_id: str) -> str:
        return f"{trace_id}.trace.json"

    @staticmethod
    def info_key(trace_id: str) -> str:
        return f"{trace_id}.info.json"

    async def save(self, body: bytes, trace: PitchTrace, player_id: str | None = None) -> TraceInfo:
        sources = sorted({str(row[SOURCE_COLUMN]) for row in trace.rows})
        info = TraceInfo(
            trace_id=uuid.uuid4().hex,
            created_at=self.clock(),
            size=len(body),
            frames=len(trace.rows),
            sources=sources,
            started_at=trace.started_at,
            player_id=player_id,
        )
        await self.storage.put_bytes(self.bucket, self.trace_key(info.trace_id), body, content_type="application/json")
        await self.storage.put_bytes(
            self.bucket, self.info_key(info.trace_id), info.model_dump_json().encode(), content_type="application/json"
        )
        await self._prune()
        return info

    async def get(self, trace_id: str) -> bytes | None:
        if not is_hex_id(trace_id) or not await self.storage.object_exists(self.bucket, self.info_key(trace_id)):
            return None
        return await self.storage.get_object(self.bucket, self.trace_key(trace_id))

    async def delete(self, trace_id: str) -> bool:
        """Remove a trace and its info; False when there is no such trace."""
        if not is_hex_id(trace_id) or not await self.storage.object_exists(self.bucket, self.info_key(trace_id)):
            return False
        await self._remove(trace_id)
        return True

    async def list_for(self, player_id: str) -> list[TraceInfo]:
        """The player's own traces, newest first."""
        return [info for info in await self.list() if info.player_id == player_id]

    async def get_for(self, player_id: str, trace_id: str) -> bytes | None:
        """The trace's JSON when it is the player's; None otherwise (someone else's looks the same as none)."""
        if not await self._is_owned_by(player_id, trace_id):
            return None
        return await self.get(trace_id)

    async def delete_for(self, player_id: str, trace_id: str) -> bool:
        if not await self._is_owned_by(player_id, trace_id):
            return False
        return await self.delete(trace_id)

    async def delete_all_for(self, player_id: str) -> int:
        """Remove every trace the player made; how many."""
        owned = await self.list_for(player_id)
        for info in owned:
            await self._remove(info.trace_id)
        return len(owned)

    async def _is_owned_by(self, player_id: str, trace_id: str) -> bool:
        if not is_hex_id(trace_id) or not await self.storage.object_exists(self.bucket, self.info_key(trace_id)):
            return False
        info = TraceInfo.model_validate_json(await self.storage.get_object(self.bucket, self.info_key(trace_id)))
        return info.player_id == player_id

    async def _prune(self) -> None:
        """Drop traces beyond the count cap (the oldest) and any older than the age cap."""
        too_old = self.clock() - self.max_age_s
        for rank, trace in enumerate(await self.list()):
            if rank >= self.max_count or trace.created_at < too_old:
                await self._remove(trace.trace_id)

    async def _remove(self, trace_id: str) -> None:
        """The info goes first: a trace without info does not exist."""
        for key in (self.info_key(trace_id), self.trace_key(trace_id)):
            await self.storage.delete_object(self.bucket, key)

    async def list(self) -> list[TraceInfo]:
        """Every trace, newest first."""
        found = [
            TraceInfo.model_validate_json(await self.storage.get_object(self.bucket, name))
            for name in await list_names(self.storage, self.bucket)
            if name and name.endswith(".info.json")
        ]
        return sorted(found, key=lambda i: i.created_at, reverse=True)

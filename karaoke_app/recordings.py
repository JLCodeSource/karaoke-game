"""Recordings: a singer's take of a song (audio, or audio and video) kept in MinIO under their account.

Objects in the private recordings bucket (nothing here is ever served except through the API, to its owner):

==========================  ==================================================================================
``{player_id}.{id}.media``  the recorded bytes, as the phone's MediaRecorder made them (``audio/webm``, ``video/mp4``...)
``{player_id}.{id}.json``   ``RecordingInfo``: the song, the kind, the type, the size, when, and the start offset
==========================  ==================================================================================

Where the bytes come from is a ``RecordingSource``: the HTTP upload (the browser sends the finished take) now, the
phone connection of ``karaoke-9pd`` later (it feeds chunks as they arrive). Playback with the backing is done by the
page: it plays the take and the song's accompaniment together, ``offset_ms`` apart.
"""

import time
import uuid
from collections.abc import AsyncIterator
from typing import Protocol

from pydantic import BaseModel, Field

from ids import is_hex_id
from store import ObjectStorage, list_names

ALLOWED_KINDS = ("audio", "video")


class RecordingSource(Protocol):
    """Something that yields a take's bytes: the upload, or a phone's stream (tests feed one from a synthetic clip)."""

    content_type: str

    def chunks(self) -> AsyncIterator[bytes]: ...


class TooLargeError(Exception):
    """The take is bigger than the limit."""


class EmptyError(Exception):
    """The source gave no bytes."""


class RecordingInfo(BaseModel):
    recording_id: str
    player_id: str
    song_id: str
    kind: str = Field(pattern="^(audio|video)$")
    content_type: str
    size: int
    created_at: float
    offset_ms: int = 0  # how long after the backing started the take began: lines the two up on playback
    entry_id: str | None = None  # the queue turn a TV filmed it in; a turn keeps one video


class RecordingStore:
    def __init__(self, storage: ObjectStorage, bucket: str, max_bytes: int) -> None:
        self.storage = storage
        self.bucket = bucket
        self.max_bytes = max_bytes

    @staticmethod
    def media_key(player_id: str, recording_id: str) -> str:
        return f"{player_id}.{recording_id}.media"

    @staticmethod
    def info_key(player_id: str, recording_id: str) -> str:
        return f"{player_id}.{recording_id}.json"

    async def save(
        self,
        player_id: str,
        song_id: str,
        kind: str,
        source: RecordingSource,
        *,
        offset_ms: int = 0,
        entry_id: str | None = None,
    ) -> RecordingInfo:
        """Read the source to its end and keep it (the info goes last: a take without info does not exist)."""
        parts: list[bytes] = []
        size = 0
        async for chunk in source.chunks():
            size += len(chunk)
            if size > self.max_bytes:
                raise TooLargeError
            parts.append(chunk)
        if size == 0:
            raise EmptyError
        info = RecordingInfo(
            recording_id=uuid.uuid4().hex,
            player_id=player_id,
            song_id=song_id,
            kind=kind,
            content_type=source.content_type,
            size=size,
            created_at=time.time(),
            offset_ms=offset_ms,
            entry_id=entry_id,
        )
        await self.storage.put_bytes(
            self.bucket, self.media_key(player_id, info.recording_id), b"".join(parts), content_type=source.content_type
        )
        await self.storage.put_bytes(
            self.bucket,
            self.info_key(player_id, info.recording_id),
            info.model_dump_json().encode(),
            content_type="application/json",
        )
        return info

    async def get_info(self, player_id: str, recording_id: str) -> RecordingInfo | None:
        key = self.info_key(player_id, recording_id)
        if not is_hex_id(recording_id) or not await self.storage.object_exists(self.bucket, key):
            return None
        return RecordingInfo.model_validate_json(await self.storage.get_object(self.bucket, key))

    async def get_media(self, player_id: str, recording_id: str) -> bytes:
        return await self.storage.get_object(self.bucket, self.media_key(player_id, recording_id))

    async def list_for(
        self,
        player_id: str,
        song_id: str | None = None,
        kind: str | None = None,
    ) -> list[RecordingInfo]:
        """The player's takes, newest first (only theirs: the name starts with their id)."""
        found = []
        for name in await list_names(self.storage, self.bucket):
            if name and name.startswith(f"{player_id}.") and name.endswith(".json"):
                info = await self.get_info(player_id, name.removeprefix(f"{player_id}.").removesuffix(".json"))
                if info and (song_id is None or info.song_id == song_id) and (kind is None or info.kind == kind):
                    found.append(info)
        return sorted(found, key=lambda i: i.created_at, reverse=True)

    async def delete(self, player_id: str, recording_id: str) -> bool:
        """Remove a take (media, then info); False when the player has no such take."""
        if await self.get_info(player_id, recording_id) is None:
            return False
        await self.storage.delete_object(self.bucket, self.media_key(player_id, recording_id))
        await self.storage.delete_object(self.bucket, self.info_key(player_id, recording_id))
        return True

    async def delete_all(self, player_id: str) -> int:
        """Remove every take the player has; how many."""
        takes = await self.list_for(player_id)
        for info in takes:
            await self.delete(player_id, info.recording_id)
        return len(takes)

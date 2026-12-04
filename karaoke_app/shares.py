"""Private share links for a recording (karaoke-video-share-link). Stub: the tests name what it must do."""

import time
from collections.abc import Callable

from pydantic import BaseModel

from store import ObjectStorage


class ShareInfo(BaseModel):
    share_id: str
    player_id: str
    recording_id: str
    created_at: float
    expires_at: float | None = None


class ShareStore:
    def __init__(self, storage: ObjectStorage, bucket: str, clock: Callable[[], float] = time.time) -> None:
        self.storage = storage
        self.bucket = bucket
        self.clock = clock

    async def create(self, player_id: str, recording_id: str, expires_in: float | None = None) -> tuple[ShareInfo, str]:  # noqa: ARG002 - a stub until the feat: commit
        return ShareInfo(share_id="", player_id=player_id, recording_id=recording_id, created_at=0), ""

    async def find(self, token: str) -> ShareInfo | None:  # noqa: ARG002 - a stub until the feat: commit
        return None

    async def list_for(self, player_id: str, recording_id: str | None = None) -> list[ShareInfo]:  # noqa: ARG002 - a stub until the feat: commit
        return []

    async def revoke(self, player_id: str, share_id: str) -> bool:  # noqa: ARG002 - a stub until the feat: commit
        return False

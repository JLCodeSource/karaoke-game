"""Private share links for a recording (karaoke-video-share-link; docs/security/recording-share-links.md).

The owner makes a link; anyone holding it can watch that one recording until the owner revokes it or it expires.

* the token is ``secrets.token_urlsafe(32)`` (256 random bits) and is shown to the owner once, when it is made
* only the token's SHA-256 is kept, as the object's name (``share.{sha256}.json`` in the recordings bucket), so the
  bucket's contents cannot be turned back into a working link
* revoking deletes that object; an expired share is treated as gone
"""

import hashlib
import re
import secrets
import time
import uuid
from collections.abc import Callable

from pydantic import BaseModel

from store import ObjectStorage, list_names

TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")  # what secrets.token_urlsafe(32) makes
PREFIX = "share."
SUFFIX = ".json"


class ShareInfo(BaseModel):
    share_id: str
    player_id: str
    recording_id: str
    created_at: float
    expires_at: float | None = None


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class ShareStore:
    def __init__(self, storage: ObjectStorage, bucket: str, clock: Callable[[], float] = time.time) -> None:
        self.storage = storage
        self.bucket = bucket
        self.clock = clock

    @staticmethod
    def key(hashed: str) -> str:
        return f"{PREFIX}{hashed}{SUFFIX}"

    async def create(self, player_id: str, recording_id: str, expires_in: float | None = None) -> tuple[ShareInfo, str]:
        """A new share of the recording, and its token (which is not kept: only its hash is)."""
        token = secrets.token_urlsafe(32)
        now = self.clock()
        share = ShareInfo(
            share_id=uuid.uuid4().hex,
            player_id=player_id,
            recording_id=recording_id,
            created_at=now,
            expires_at=None if expires_in is None else now + expires_in,
        )
        await self._put(token_hash(token), share)
        return share, token

    async def find(self, token: str) -> ShareInfo | None:
        """The share this token opens; None when it is malformed, unknown, revoked or expired."""
        if not TOKEN_PATTERN.fullmatch(token):
            return None
        share = await self._get(token_hash(token))
        if share is None or (share.expires_at is not None and self.clock() >= share.expires_at):
            return None
        return share

    async def list_for(self, player_id: str, recording_id: str | None = None) -> list[ShareInfo]:
        """The player's shares (of one recording, when given), newest first."""
        found = [share for _, share in await self._owned(player_id, recording_id)]
        return sorted(found, key=lambda s: s.created_at, reverse=True)

    async def revoke(self, player_id: str, share_id: str) -> bool:
        """Remove the player's share; False when they have no such share."""
        for hashed, share in await self._owned(player_id):
            if share.share_id == share_id:
                await self.storage.delete_object(self.bucket, self.key(hashed))
                return True
        return False

    async def revoke_all(self, player_id: str, recording_id: str | None = None) -> int:
        """Remove the player's shares (of one recording, when given); how many were removed."""
        owned = await self._owned(player_id, recording_id)
        for hashed, _ in owned:
            await self.storage.delete_object(self.bucket, self.key(hashed))
        return len(owned)

    async def _put(self, hashed: str, share: ShareInfo) -> None:
        await self.storage.put_bytes(
            self.bucket, self.key(hashed), share.model_dump_json().encode(), content_type="application/json"
        )

    async def _get(self, hashed: str) -> ShareInfo | None:
        key = self.key(hashed)
        if not await self.storage.object_exists(self.bucket, key):
            return None
        return ShareInfo.model_validate_json(await self.storage.get_object(self.bucket, key))

    async def _owned(self, player_id: str, recording_id: str | None = None) -> list[tuple[str, ShareInfo]]:
        """The player's shares (of one recording, when given), each with the hash its object is named by."""
        return [
            (hashed, share)
            for hashed, share in await self._all()
            if share.player_id == player_id and (recording_id is None or share.recording_id == recording_id)
        ]

    async def _all(self) -> list[tuple[str, ShareInfo]]:
        found = []
        for name in await list_names(self.storage, self.bucket):
            if name and name.startswith(PREFIX) and name.endswith(SUFFIX):
                hashed = name.removeprefix(PREFIX).removesuffix(SUFFIX)
                share = await self._get(hashed)
                if share is not None:
                    found.append((hashed, share))
        return found

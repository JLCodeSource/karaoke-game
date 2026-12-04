"""HTTP API for share links (karaoke-video-share-link; docs/security/recording-share-links.md).

The owner, signed in:

* ``POST   /api/v1/recordings/{id}/shares``  ``{"expires_in_days": 1-365 | null}``; 201 with the share, its token and
  the viewer's path (``/watch.html#<token>``). The token is shown this once.
* ``GET    /api/v1/recordings/{id}/shares``  the recording's live shares (never their tokens)
* ``DELETE /api/v1/shares/{share_id}``        revoke one

Anyone holding the token (no session):

* ``GET /api/v1/shared/{token}``        the recording's kind, type and date: nothing about the owner
* ``GET /api/v1/shared/{token}/media``  its bytes (Range supported)

A share of someone else's recording, an unknown, malformed, expired or revoked token, and a deleted recording are all
the same 404.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from deps import get_recordings, get_shares
from players_routes import PlayerDep, same_origin
from ranged import ranged_response
from rate_limit import limited
from recordings import RecordingInfo, RecordingStore
from recordings_routes import owned
from shares import ShareInfo, ShareStore

router = APIRouter()
RecordingsDep = Annotated[RecordingStore, Depends(get_recordings)]
SharesDep = Annotated[ShareStore, Depends(get_shares)]
DAY = 86400
# The open routes take only a token: one allowance per address for both, so guessing is slow (and alternating the
# two routes doesn't double it). Not same-origin: a link opened from a chat app arrives from elsewhere.
shared_view_limit = limited("shared-views", lambda settings: settings.rate_limit_shared_views)


class ShareRequest(BaseModel):
    expires_in_days: int | None = Field(default=None, ge=1, le=365)


class NewShare(BaseModel):
    share: ShareInfo
    token: str
    path: str


class SharedRecording(BaseModel):
    """What a viewer is told about the recording: enough to play it, nothing about whose it is."""

    kind: str
    content_type: str
    created_at: float


@router.post(
    "/api/v1/recordings/{recording_id}/shares",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(same_origin)],
)
async def create_share(
    recording_id: str, body: ShareRequest, player: PlayerDep, recordings: RecordingsDep, shares: SharesDep
) -> NewShare:
    await owned(recordings, player.player_id, recording_id)
    expires_in = None if body.expires_in_days is None else body.expires_in_days * DAY
    share, token = await shares.create(str(player.player_id), recording_id, expires_in)
    return NewShare(share=share, token=token, path=f"/watch.html#{token}")


@router.get("/api/v1/recordings/{recording_id}/shares")
async def list_shares(
    recording_id: str, player: PlayerDep, recordings: RecordingsDep, shares: SharesDep
) -> dict[str, list[ShareInfo]]:
    await owned(recordings, player.player_id, recording_id)
    return {"shares": await shares.list_for(str(player.player_id), recording_id)}


@router.delete("/api/v1/shares/{share_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(same_origin)])
async def revoke_share(share_id: str, player: PlayerDep, shares: SharesDep) -> Response:
    if not await shares.revoke(str(player.player_id), share_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Share not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/api/v1/shared/{token}", dependencies=shared_view_limit)
async def shared(token: str, recordings: RecordingsDep, shares: SharesDep) -> SharedRecording:
    info = await _shared(recordings, shares, token)
    return SharedRecording(kind=info.kind, content_type=info.content_type, created_at=info.created_at)


@router.get("/api/v1/shared/{token}/media", dependencies=shared_view_limit)
async def shared_media(token: str, request: Request, recordings: RecordingsDep, shares: SharesDep) -> Response:
    info = await _shared(recordings, shares, token)
    return ranged_response(request, await recordings.get_media(info.player_id, info.recording_id), info.content_type)


async def _shared(recordings: RecordingStore, shares: ShareStore, token: str) -> RecordingInfo:
    """The recording a live share opens; the one 404 for every dead or wrong link."""
    share = await shares.find(token)
    info = None if share is None else await recordings.get_info(share.player_id, share.recording_id)
    if info is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This link does not work any more")
    return info

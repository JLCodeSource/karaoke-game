"""HTTP API for a signed-in player's recordings (private: only the owner can list, play or delete a take).

* ``POST   /api/v1/recordings?song_id=&kind=audio|video&offset_ms=``  the take as the request body (its Content-Type
  is kept; 201 with the take's details, 413 when too large)
* ``GET    /api/v1/me/recordings[?song_id=&kind=]``                     the player's takes, newest first
* ``GET    /api/v1/recordings/{id}``                                    the take's bytes (Range supported)
* ``DELETE /api/v1/recordings/{id}``                                    remove it
* ``DELETE /api/v1/me/recordings``                                      remove all of the player's takes (``{"deleted": n}``)
"""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from deps import get_recordings
from players_routes import PlayerDep, same_origin
from ranged import ranged_response
from recordings import EmptyError, RecordingInfo, RecordingStore, TooLargeError
from shared.schemas.song_package import SONG_ID_PATTERN

router = APIRouter()
StoreDep = Annotated[RecordingStore, Depends(get_recordings)]
MEDIA_TYPES = ("audio/", "video/")


class RequestSource:
    """A take arriving as an HTTP body."""

    def __init__(self, request: Request, content_type: str) -> None:
        self._request = request
        self.content_type = content_type

    def chunks(self) -> AsyncIterator[bytes]:
        return self._request.stream()


@router.post("/api/v1/recordings", status_code=status.HTTP_201_CREATED, dependencies=[Depends(same_origin)])
async def upload(
    request: Request,
    player: PlayerDep,
    store: StoreDep,
    song_id: Annotated[str, Query(pattern=SONG_ID_PATTERN)],
    kind: Annotated[str, Query(pattern="^(audio|video)$")] = "audio",
    offset_ms: Annotated[int, Query(ge=0, le=3_600_000)] = 0,
) -> RecordingInfo:
    # Keep the codecs parameter (audio/webm;codecs=opus) so the page can play it back the way it was made
    full_type = request.headers.get("content-type", "")
    content_type = full_type.split(";")[0].strip().lower()
    if not content_type.startswith(MEDIA_TYPES):
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Send audio/* or video/*")
    if kind == "video" and not content_type.startswith("video/"):
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "A video take must be sent as video/*")
    try:
        return await store.save(str(player.player_id), song_id, kind, RequestSource(request, full_type), offset_ms=offset_ms)
    except TooLargeError as err:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "That recording is too large") from err
    except EmptyError as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The recording is empty") from err


@router.get("/api/v1/me/recordings")
async def mine(
    player: PlayerDep,
    store: StoreDep,
    song_id: Annotated[str | None, Query(pattern=SONG_ID_PATTERN)] = None,
    kind: Annotated[str | None, Query(pattern="^(audio|video)$")] = None,
) -> dict[str, list[RecordingInfo]]:
    return {"recordings": await store.list_for(str(player.player_id), song_id, kind)}


@router.get("/api/v1/recordings/{recording_id}")
async def play(recording_id: str, request: Request, player: PlayerDep, store: StoreDep) -> Response:
    info = await owned(store, player.player_id, recording_id)
    return ranged_response(request, await store.get_media(str(player.player_id), recording_id), info.content_type)


@router.delete(
    "/api/v1/recordings/{recording_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(same_origin)]
)
async def remove(recording_id: str, player: PlayerDep, store: StoreDep) -> Response:
    if not await store.delete(str(player.player_id), recording_id):
        raise _not_found()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/api/v1/me/recordings", dependencies=[Depends(same_origin)])
async def remove_all_mine(player: PlayerDep, store: StoreDep) -> dict[str, int]:
    return {"deleted": await store.delete_all(str(player.player_id))}


async def owned(store: RecordingStore, player_id: object, recording_id: str) -> RecordingInfo:
    """The player's recording, or the 404 that someone else's recording gets too (share links use it as well)."""
    info = await store.get_info(str(player_id), recording_id)
    if info is None:
        raise _not_found()
    return info


def _not_found() -> HTTPException:
    """The one answer for a take that is missing or someone else's, so another player's take is never revealed."""
    return HTTPException(status.HTTP_404_NOT_FOUND, "Recording not found")

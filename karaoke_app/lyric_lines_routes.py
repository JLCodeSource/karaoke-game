"""A host's corrections to a song's lyric lines: saved beside the original lyrics, which are kept."""

from fastapi import APIRouter, Depends, status

from api import Store, known_song
from auth import require_host
from models import LyricLinesEdit, LyricLineVersions
from shared.schemas.song_package import LyricItem

router = APIRouter()


@router.get("/api/v1/songs/{song_id}/lyric-lines")
async def get_lyric_lines(song_id: str, store: Store) -> LyricLineVersions:
    """The song's lyric lines as stored, and the host's corrected copy if there is one: what the lyrics page edits."""
    song_id = await known_song(song_id, store)
    return LyricLineVersions(original=await store.get_lyrics(song_id), edited=await store.get_edited_lyrics(song_id))


@router.put("/api/v1/songs/{song_id}/lyric-lines", dependencies=[Depends(require_host)])
async def put_lyric_lines(song_id: str, body: LyricLinesEdit, store: Store) -> dict[str, int]:
    """Save corrected lyric lines, in time order. The song's own lyrics are kept."""
    song_id = await known_song(song_id, store)
    lines = sorted((LyricItem(**line.model_dump()) for line in body.lines), key=lambda line: line.start)
    await store.put_edited_lyrics(song_id, lines)
    return {"lines": len(lines)}


@router.delete(
    "/api/v1/songs/{song_id}/lyric-lines", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_host)]
)
async def revert_lyric_lines(song_id: str, store: Store) -> None:
    """Drop the correction: the player goes back to the song's own lyrics."""
    await store.delete_edited_lyrics(await known_song(song_id, store))

"""A host's corrections to a song's lyric lines: saved beside the original lyrics, which are kept."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from auth import require_host
from deps import get_store
from models import LyricLinesEdit, LyricLineVersions
from shared.schemas.song_package import SONG_ID_PATTERN, LyricItem
from store import SongStore

router = APIRouter()
Store = Annotated[SongStore, Depends(get_store)]


async def _known(song_id: str, store: SongStore) -> str:
    if not SONG_ID_PATTERN.fullmatch(song_id) or await store.get_song(song_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Song not found")
    return song_id


@router.get("/api/v1/songs/{song_id}/lyric-lines")
async def get_lyric_lines(song_id: str, store: Store) -> LyricLineVersions:
    """The song's lyric lines as stored, and the host's corrected copy if there is one: what the lyrics page edits."""
    song_id = await _known(song_id, store)
    return LyricLineVersions(original=await store.get_lyrics(song_id), edited=await store.get_edited_lyrics(song_id))


@router.put("/api/v1/songs/{song_id}/lyric-lines", dependencies=[Depends(require_host)])
async def put_lyric_lines(song_id: str, body: LyricLinesEdit, store: Store) -> dict[str, int]:
    """Save corrected lyric lines, in time order. The song's own lyrics are kept."""
    song_id = await _known(song_id, store)
    lines = sorted((LyricItem(**line.model_dump()) for line in body.lines), key=lambda line: line.start)
    await store.put_edited_lyrics(song_id, lines)
    return {"lines": len(lines)}

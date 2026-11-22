"""
Add catalog rows for songs that are in storage but not in the catalog (songs stored before the catalog existed).

Safe to run any number of times: songs already in the catalog are skipped. The app runs it at startup; it can also
be run by hand with ``uv run python backfill.py`` (needs DATABASE_URL and the MinIO settings).
"""

import asyncio
import hashlib
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError

from catalog import Catalog, CatalogStore, SongDoc, StoredFile
from shared.utils.logger import logger
from status import compute_status
from store import SongStore


@dataclass(frozen=True)
class BackfillResult:
    added: int
    skipped: int
    failed: int


async def backfill(store: SongStore, catalog: CatalogStore) -> BackfillResult:
    """Copy every stored song that has no catalog row into the catalog, with its source file's SHA-256."""
    added = skipped = failed = 0
    for song in await store.list_songs():
        if await catalog.get(song.song_id) is not None:
            skipped += 1
            continue
        try:
            audio = await store.storage.get_object(store.settings.source_bucket, song.audio_key)
            current = await compute_status(store, song.song_id)
            files = {"source": StoredFile(key=song.audio_key, sha256=hashlib.sha256(audio).hexdigest(), size=len(audio))}
            doc = SongDoc(
                title=song.manifest.title,
                artist=song.manifest.artist,
                language=song.manifest.language,
                duration=song.manifest.duration,
                notes=song.manifest.notes,
                has_lyrics=song.has_lyrics,
                files=files,
            )
            await catalog.add(
                uuid.UUID(song.song_id),
                doc,
                status=current.status if current else "queued",
                created_at=datetime.fromtimestamp(song.created_at, UTC),
            )
            added += 1
        except IntegrityError:  # added meanwhile by a concurrent run
            skipped += 1
        except Exception as err:  # one unreadable song must not stop the rest
            logger.warning("backfill: could not add %s: %s", song.song_id, err)
            failed += 1
    if added or failed:
        logger.info("backfill: %d added, %d already present, %d failed", added, skipped, failed)
    return BackfillResult(added, skipped, failed)


def _main() -> None:  # pragma: no cover - manual use
    from db import make_engine, make_sessions, upgrade
    from settings import get_settings
    from shared.utils.minio import MinioClient

    url = get_settings().database_url
    if not url:
        msg = "DATABASE_URL is not set"
        raise SystemExit(msg)
    upgrade(url)

    async def run() -> BackfillResult:
        engine = make_engine(url)
        try:
            return await backfill(SongStore(MinioClient(), get_settings()), Catalog(make_sessions(engine)))
        finally:
            await engine.dispose()

    print(asyncio.run(run()))


if __name__ == "__main__":
    _main()

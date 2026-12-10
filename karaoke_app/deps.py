"""FastAPI dependencies: the store and the publisher. Tests override these with in-memory fakes."""

import contextlib
from functools import lru_cache
from typing import Annotated

import httpx
from fastapi import Depends, Request

from catalog import Catalog
from cover_backfill import CoverSummary
from lyrics_fetch import BackfillSummary
from lyrics_jobs import BackfillJobs
from music_index import ScanCounts
from music_library import MusicLibrary
from pitch_traces import PitchTraceStore
from publisher import Publisher, RedpandaPublisher
from recordings import RecordingStore
from settings import Settings, get_settings
from shared.utils.minio import MinioClient
from shares import ShareStore
from singing_queue import SingingQueue
from store import SongStore


@lru_cache(maxsize=1)
def _publisher() -> RedpandaPublisher:
    return RedpandaPublisher()


async def shutdown_publisher() -> None:
    with contextlib.suppress(Exception):
        await _publisher().close()


def get_publisher() -> Publisher:
    return _publisher()


@lru_cache(maxsize=1)
def _lookup_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(follow_redirects=False)  # lookups.safe_get follows, and checks, redirects itself


def get_lookup_client() -> httpx.AsyncClient:
    """The HTTP client for online lookups (LRCLIB). Tests override it with a mock transport."""
    return _lookup_client()


def get_store(settings: Annotated[Settings, Depends(get_settings)]) -> SongStore:
    return SongStore(MinioClient(), settings)


def get_queue(request: Request) -> SingingQueue | None:
    """The shared singing queue, or None when the app runs without a database."""
    return getattr(request.app.state, "queue", None)


def get_catalog(request: Request) -> Catalog | None:
    """The song catalog, or None when the app runs without a database."""
    return getattr(request.app.state, "catalog", None)


def get_backfill_jobs(request: Request) -> BackfillJobs[BackfillSummary]:
    """The lyrics backfill jobs of this app (in memory: one process runs them)."""
    jobs: BackfillJobs[BackfillSummary] = request.app.state.backfill_jobs
    return jobs


def get_cover_jobs(request: Request) -> BackfillJobs[CoverSummary]:
    """The cover backfill jobs of this app (in memory: one process runs them)."""
    jobs: BackfillJobs[CoverSummary] = request.app.state.cover_jobs
    return jobs


def get_music_library(request: Request) -> MusicLibrary | None:
    """The music index, or None when the app runs without a database."""
    return getattr(request.app.state, "music_library", None)


def get_music_jobs(request: Request) -> BackfillJobs[ScanCounts]:
    """The music scans of this app (in memory: one process runs them)."""
    jobs: BackfillJobs[ScanCounts] = request.app.state.music_jobs
    return jobs


def get_recordings(settings: Annotated[Settings, Depends(get_settings)]) -> RecordingStore:
    return RecordingStore(MinioClient(), settings.recordings_bucket, settings.max_upload_bytes)


def get_shares(settings: Annotated[Settings, Depends(get_settings)]) -> ShareStore:
    """Share links live beside the recordings they open (karaoke-video-share-link)."""
    return ShareStore(MinioClient(), settings.recordings_bucket)


def get_pitch_traces(settings: Annotated[Settings, Depends(get_settings)]) -> PitchTraceStore:
    return PitchTraceStore(
        MinioClient(),
        settings.pitch_traces_bucket,
        max_count=settings.pitch_trace_max_count,
        max_age_days=settings.pitch_trace_max_age_days,
    )

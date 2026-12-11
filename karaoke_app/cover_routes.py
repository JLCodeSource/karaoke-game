"""
Cover art for the songs that have none, as a background job (a host opens both routes; the API key does not):

* ``POST /api/v1/covers/backfill``           start it; the job comes back at once (409 while one is running)
* ``GET /api/v1/covers/backfill/{job_id}``   how far it has got, and what became of each song so far

Each song gets the cover of the music-folder file with the same audio, else one looked up online (unless
ENRICH_ONLINE=0). Songs that already have a cover are skipped, so it is safe to run again.
"""

from collections.abc import Awaitable
from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from api import Cat, Config, Lookup, Store
from auth import require_host
from cover_backfill import CoverSummary, Outcome, backfill_covers
from deps import get_cover_jobs
from lyrics_jobs import BackfillJob, BackfillJobs, BackfillRunning, JobState, Progress
from music_routes import Scanner

router = APIRouter()
LOOKUP_INTERVAL: float | None = None  # None: the pace every MusicBrainz lookup shares (lookups.MUSICBRAINZ)
CoverJobs = Annotated[BackfillJobs[CoverSummary], Depends(get_cover_jobs)]


class CoverOutcome(BaseModel):
    song_id: str
    title: str
    outcome: Outcome
    reason: str | None = None


class CoverStatus(BaseModel):
    job_id: str
    state: JobState
    total: int
    processed: int
    from_folder: int
    found_online: int
    not_found: int
    skipped: int
    failed: int
    results: list[CoverOutcome]
    error: str | None = None

    @classmethod
    def of(cls, job: BackfillJob[CoverSummary]) -> "CoverStatus":
        return cls(
            job_id=job.job_id, state=job.state, total=job.total, processed=job.processed, error=job.error, **asdict(job.counts)
        )


@router.post(
    "/api/v1/covers/backfill",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=CoverStatus,
    dependencies=[Depends(require_host)],
    responses={409: {"description": "a cover backfill is already running; its job_id is in the body"}},
)
async def backfill_all_covers(
    store: Store, catalog: Cat, settings: Config, client: Lookup, scanner: Scanner, jobs: CoverJobs, response: Response
) -> CoverStatus | JSONResponse:
    """Start finding covers for every catalog song without one, and return the job at once (poll its status)."""
    if catalog is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "the song catalog is not configured")
    online = client if settings.enrich_online else None

    def work(progress: Progress[CoverSummary]) -> Awaitable[CoverSummary]:
        return backfill_covers(store, catalog, online, scanner, interval=LOOKUP_INTERVAL, on_progress=progress)

    try:
        job = jobs.start(work)
    except BackfillRunning as running:
        return JSONResponse(
            {"detail": "a cover backfill is already running", **CoverStatus.of(running.job).model_dump()},
            status_code=status.HTTP_409_CONFLICT,
        )
    response.headers["Location"] = f"/api/v1/covers/backfill/{job.job_id}"
    return CoverStatus.of(job)


@router.get("/api/v1/covers/backfill/{job_id}", dependencies=[Depends(require_host)])
async def cover_backfill_status(job_id: str, jobs: CoverJobs) -> CoverStatus:
    """How far a cover backfill has got (state, songs done of the total, the counts and each song's result so far)."""
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such cover backfill job")
    return CoverStatus.of(job)

"""HTTP API of "Find what's missing": every missing name, lyric, word timing, cover and album, looked up in turn.

* ``GET  /api/v1/find-missing``         the latest run's counts (no song details), so every device can follow it
* ``POST /api/v1/find-missing``         start one (host): 409 while one is going
* ``POST /api/v1/find-missing/cancel``  stop it (host)
* ``POST /api/v1/find-missing/resume``  carry on with what it left, failed lookups included (host)

ENRICH_ONLINE=0 switches starting and resuming off.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from api import Cat, Config, Lookup, Store
from auth import require_host
from catalog import Catalog
from find_missing_job import FindMissingJob
from find_missing_lookups import Lookups, plan
from find_missing_store import Progress, RunInProgressError, RunState
from music_folders_routes import Library
from music_routes import Scanner

router = APIRouter()


def get_find_missing(request: Request) -> FindMissingJob | None:
    """The job runner, or None when the app runs without a database."""
    return getattr(request.app.state, "find_missing", None)


Job = Annotated[FindMissingJob | None, Depends(get_find_missing)]


class RunOut(BaseModel):
    state: RunState
    queued: int
    done: int
    found: int
    not_found: int
    failed: int
    remaining: int
    paused_until: str | None  # set while it waits between batches

    @classmethod
    def of(cls, run: Progress) -> "RunOut":
        return cls(
            state=run.state,
            queued=run.queued,
            done=run.done,
            found=run.found,
            not_found=run.not_found,
            failed=run.failed,
            remaining=run.remaining,
            paused_until=run.paused_until.isoformat() if run.paused_until else None,
        )


class FindMissingStatus(BaseModel):
    online: bool  # online lookups are on (ENRICH_ONLINE is not 0)
    run: RunOut | None


async def _status(job: FindMissingJob | None, *, online: bool) -> FindMissingStatus:
    latest = await job.runs.latest() if job else None
    return FindMissingStatus(online=online, run=RunOut.of(latest) if latest else None)


def _need_online(job: FindMissingJob | None, catalog: Catalog | None, *, online: bool) -> tuple[FindMissingJob, Catalog]:
    if job is None or catalog is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "the song catalog is not configured")
    if not online:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Online lookups are switched off (ENRICH_ONLINE=0)")
    return job, catalog


@router.get("/api/v1/find-missing")
async def find_missing_status(job: Job, settings: Config) -> FindMissingStatus:
    return await _status(job, online=settings.enrich_online)


@router.post("/api/v1/find-missing", status_code=status.HTTP_202_ACCEPTED, dependencies=[Depends(require_host)])
async def start_find_missing(
    job: Job, library: Library, catalog: Cat, store: Store, client: Lookup, scanner: Scanner, settings: Config
) -> FindMissingStatus:
    running, known = _need_online(job, catalog, online=settings.enrich_online)
    if await running.runs.active() is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Already finding what's missing")
    planned = await plan(library, known, store)
    try:
        run_id = await running.runs.create(planned)
    except RunInProgressError as err:
        raise HTTPException(status.HTTP_409_CONFLICT, "Already finding what's missing") from err
    await running.launch(run_id, Lookups(library, known, store, client, scanner))
    return await _status(running, online=settings.enrich_online)


@router.post("/api/v1/find-missing/cancel", dependencies=[Depends(require_host)])
async def cancel_find_missing(job: Job, settings: Config) -> FindMissingStatus:
    run_id = await job.runs.active() if job else None
    if job is None or run_id is None or not await job.runs.cancel(run_id):
        raise HTTPException(status.HTTP_409_CONFLICT, "Nothing is being looked for")
    await job.stop()
    return await _status(job, online=settings.enrich_online)


@router.post("/api/v1/find-missing/resume", status_code=status.HTTP_202_ACCEPTED, dependencies=[Depends(require_host)])
async def resume_find_missing(
    job: Job, library: Library, catalog: Cat, store: Store, client: Lookup, scanner: Scanner, settings: Config
) -> FindMissingStatus:
    idle, known = _need_online(job, catalog, online=settings.enrich_online)
    latest = await idle.runs.latest()
    if latest is None or latest.state == "running" or not await idle.runs.resume(latest.run_id):
        raise HTTPException(status.HTTP_409_CONFLICT, "There is nothing to carry on with")
    await idle.launch(latest.run_id, Lookups(library, known, store, client, scanner))
    return await _status(idle, online=settings.enrich_online)

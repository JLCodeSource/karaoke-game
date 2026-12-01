"""The background job registry for the lyrics backfill: one at a time, a bounded history, cancelled at shutdown."""

import asyncio

import pytest

from lyrics_fetch import BackfillSummary
from lyrics_jobs import KEEP_JOBS, BackfillJobs, BackfillRunning, Progress


async def finishes(progress: Progress[BackfillSummary]) -> BackfillSummary:
    progress(BackfillSummary(found=1), 1, 1)
    return BackfillSummary(found=1)


async def never_ends(_: Progress[BackfillSummary]) -> BackfillSummary:
    await asyncio.Event().wait()
    return BackfillSummary()


@pytest.mark.asyncio
async def test_only_the_most_recent_jobs_are_remembered() -> None:
    jobs = BackfillJobs(BackfillSummary)
    ids = []
    for _ in range(KEEP_JOBS + 2):
        job = jobs.start(finishes)
        ids.append(job.job_id)
        await asyncio.sleep(0)
        await asyncio.sleep(0)  # let it end so the next may start
    assert [jobs.get(i) is None for i in ids] == [True, True] + [False] * KEEP_JOBS


@pytest.mark.asyncio
async def test_stopping_cancels_the_running_job_and_says_why() -> None:
    jobs = BackfillJobs(BackfillSummary)
    job = jobs.start(never_ends)
    await asyncio.sleep(0)
    with pytest.raises(BackfillRunning) as refused:
        jobs.start(finishes)
    assert refused.value.job is job
    await jobs.stop()
    assert (job.state, job.error) == ("failed", "cancelled: the app was shutting down")

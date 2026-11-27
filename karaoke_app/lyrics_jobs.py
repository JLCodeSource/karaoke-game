"""Background lyrics backfill jobs: started at once, polled by id, one running at a time (kept in memory, per process)."""

import asyncio
import uuid
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Literal

from lyrics_fetch import BackfillSummary
from shared.utils.logger import logger

JobState = Literal["running", "done", "failed"]
Progress = Callable[[BackfillSummary, int, int], None]
Work = Callable[[Progress], Awaitable[BackfillSummary]]
KEEP_JOBS = 20  # finished jobs remembered for polling


@dataclass
class BackfillJob:
    job_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    state: JobState = "running"
    total: int = 0
    processed: int = 0
    counts: BackfillSummary = field(default_factory=BackfillSummary)
    error: str | None = None

    def update(self, counts: BackfillSummary, processed: int, total: int) -> None:
        self.counts, self.processed, self.total = counts, processed, total


class BackfillRunning(Exception):  # noqa: N818 - a refusal, not a fault
    def __init__(self, job: BackfillJob) -> None:
        super().__init__(job.job_id)
        self.job = job


class BackfillJobs:
    def __init__(self) -> None:
        self._jobs: OrderedDict[str, BackfillJob] = OrderedDict()
        self._tasks: set[asyncio.Task[None]] = set()

    def start(self, work: Work) -> BackfillJob:
        """Run ``work`` in the background and return its job now, or raise ``BackfillRunning`` for the one in progress."""
        for running in self._jobs.values():
            if running.state == "running":
                raise BackfillRunning(running)
        job = BackfillJob()
        self._jobs[job.job_id] = job
        while len(self._jobs) > KEEP_JOBS:
            self._jobs.popitem(last=False)
        task = asyncio.create_task(self._run(job, work))
        self._tasks.add(task)  # the loop only holds a weak reference to a task
        task.add_done_callback(self._tasks.discard)
        return job

    def get(self, job_id: str) -> BackfillJob | None:
        return self._jobs.get(job_id)

    async def stop(self) -> None:
        """Cancel what is still running (the app is shutting down)."""
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    @staticmethod
    async def _run(job: BackfillJob, work: Work) -> None:
        try:
            job.counts = await work(job.update)
        except asyncio.CancelledError:
            job.state, job.error = "failed", "cancelled: the app was shutting down"
            raise
        except Exception as err:  # whatever happens, the job must end, or nothing could start after it
            logger.exception("lyrics backfill job %s failed", job.job_id)
            job.state, job.error = "failed", f"{type(err).__name__}: {err}"
        else:
            job.state = "done"

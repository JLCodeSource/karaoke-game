"""Running the find-missing job inside the app: one background task, picked up again after a restart."""

import asyncio
import contextlib

from fastapi import FastAPI

from deps import get_lookup_client
from find_missing import Perform, Runner, log_failure
from find_missing_lookups import Lookups
from find_missing_store import RunStore
from music_routes import scanner_for
from settings import get_settings
from shared.utils.logger import logger
from shared.utils.minio import MinioClient
from store import SongStore


def lookups_for_app(app: FastAPI) -> Perform:
    """The lookups a run left by the last process uses."""
    settings = get_settings()
    return Lookups(
        app.state.music_library,
        app.state.catalog,
        SongStore(MinioClient(), settings),
        get_lookup_client(),
        scanner_for(settings),
    )


class FindMissingJob:
    def __init__(self, runs: RunStore) -> None:
        self.runs = runs
        self._task: asyncio.Task[None] | None = None

    async def launch(self, run_id: int, perform: Perform) -> None:
        """Work through the run in the background, in place of any task still going."""
        await self.stop()
        self._task = asyncio.create_task(self._run(run_id, perform))

    async def resume_active(self, app: FastAPI) -> None:
        """Carry on with the run the last process left going, unless online lookups are off."""
        run_id = await self.runs.active()
        if run_id is not None and get_settings().enrich_online:
            await self.launch(run_id, lookups_for_app(app))

    async def stop(self) -> None:
        """Stop the task (the app is shutting down, or the run was cancelled); the run itself is left as it is."""
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _run(self, run_id: int, perform: Perform) -> None:
        settings = get_settings()
        runner = Runner(self.runs, perform, batch_size=settings.find_missing_batch, pause=settings.find_missing_pause_seconds)
        try:
            logger.info("find missing run %d: %d lookups", run_id, await self.runs.total(run_id))
            await runner.run(run_id)
            done = await self.runs.latest()
            if done:
                logger.info(
                    "find missing run %d %s: %d found, %d not found, %d failed",
                    run_id,
                    done.state,
                    done.found,
                    done.not_found,
                    done.failed,
                )
        except Exception as err:  # noqa: BLE001 - a task nobody awaits: a restart, or cancel and resume, carries on
            log_failure(f"run {run_id}", err)

"""
HTTP side of the separation service: health, status, readiness and metrics, with the command loop started alongside.

The same shape as notes_service: a FastAPI app whose lifespan starts the Redpanda command loop as a background task
and cleans it up on shutdown. The heavy work runs in a thread (``asyncio.to_thread`` in stem_separator), so the
endpoints stay responsive while a song is being separated.
"""

import asyncio
import contextlib
from collections.abc import AsyncIterator

from fastapi import FastAPI

import separation_service
from separation_engine import torch_device
from settings import get_settings
from shared.utils.endpoints import DefaultEndpoints
from shared.utils.logger import logger

SERVICE_NAME = "separation-service"


class SeparationEndpoints(DefaultEndpoints):
    """/health, /metrics, /status and /ready; the last three say whether the command loop is running."""

    def health_endpoint(self) -> dict[str, str]:
        """Healthy, plus the device in use: a GPU image that fell back to the CPU shows as ``cpu`` here."""
        device, gpu_name = torch_device()
        return {
            **super().health_endpoint(),
            "device": device,
            "cuda_available": "true" if device == "cuda" else "false",
            "gpu_name": gpu_name or "",
        }

    def metrics_endpoint(self) -> str:
        up = 1 if separation_service.handler is not None else 0
        return f"""# HELP {self.service_name}_up Service up status
# TYPE {self.service_name}_up gauge
{self.service_name}_up {up}
"""

    def status_endpoint(self) -> dict[str, str]:
        if separation_service.handler is not None:
            return {"status": "ok", "service": self.service_name}
        return {"status": "separation_service not running", "service": self.service_name}


RETRY_FIRST_SECONDS = 1.0
RETRY_MAX_SECONDS = 30.0


async def _run_commands() -> None:
    """Run the command loop; when it fails (say Redpanda is not up yet), clean up and try again with backoff."""
    first_delay = RETRY_FIRST_SECONDS
    delay = first_delay
    while True:
        try:
            await separation_service.start_separation_service()
            delay = first_delay  # it ran and returned: start again straight away
        except asyncio.CancelledError:
            raise
        except Exception:  # /health stays up; /status says not running until it recovers
            logger.exception("Separation service stopped; retrying in %.0fs", delay)
            await separation_service.cleanup_separation_service()
            await asyncio.sleep(delay)
            delay = min(delay * 2, RETRY_MAX_SECONDS)


def create_app(*, start_service: bool = True) -> FastAPI:
    """The app; ``start_service=False`` leaves the command loop off (tests)."""

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        task = asyncio.create_task(_run_commands()) if start_service else None
        if task is not None:
            logger.info("Separation service started")
        try:
            yield
        finally:
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            await separation_service.cleanup_separation_service()

    app = FastAPI(title="Separation service", lifespan=lifespan)
    SeparationEndpoints(service_name=SERVICE_NAME).register_endpoints(app)
    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn

    settings = get_settings()
    uvicorn.run(app, host=settings.host, port=settings.port)  # the image runs uvicorn itself

import contextlib
import os
from collections.abc import AsyncIterator
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from api import router as api_router
from deps import shutdown_publisher
from settings import get_settings
from shared.utils.endpoints import DefaultEndpoints
from shared.utils.logger import logger
from shared.utils.minio import MinioClient
from shared.utils.redpanda import RedpandaClient
from store import SongStore
from tracker import StatusTracker


def _frontend_dir() -> Path | None:
    """The static player: FRONTEND_DIR, ./frontend (container) or ../frontend (checkout)."""
    here = Path(__file__).resolve().parent
    for candidate in (os.getenv("FRONTEND_DIR"), here / "frontend", here.parent / "frontend"):
        if candidate and Path(candidate).is_dir():
            return Path(candidate)
    return None


@contextlib.asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    tracker = None
    if os.getenv("KARAOKE_DISABLE_TRACKER") != "1":
        tracker = StatusTracker(SongStore(MinioClient(), get_settings()), RedpandaClient(group_id="karaoke-app-status"))
        tracker.start()
        logger.info("Status tracker started")
    try:
        yield
    finally:
        if tracker:
            await tracker.stop()
        await shutdown_publisher()


app = FastAPI(title="Karaoke API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

DefaultEndpoints(service_name="karaoke-app").register_endpoints(app)
app.include_router(api_router)

_frontend = _frontend_dir()
if _frontend is not None:
    app.mount("/", StaticFiles(directory=_frontend, html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=5000)  # noqa: S104

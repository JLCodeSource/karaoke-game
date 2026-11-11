import contextlib
import os
from collections.abc import AsyncIterator

from fastapi import FastAPI

from api import router as api_router
from deps import shutdown_publisher
from settings import get_settings
from shared.utils.endpoints import DefaultEndpoints
from shared.utils.logger import logger
from shared.utils.minio import MinioClient
from shared.utils.redpanda import RedpandaClient
from store import SongStore
from tracker import StatusTracker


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

DefaultEndpoints(service_name="karaoke-app").register_endpoints(app)
app.include_router(api_router)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=5000)  # noqa: S104

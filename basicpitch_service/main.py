import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from basicpitch_service import initialize_basicpitch_service, start_basicpitch_service
from shared.utils.endpoints import DefaultEndpoints
from shared.utils.logger import logger

# Global handler for health checks
basicpitch_handler = None
background_task = None  # Store reference to background task


class BasicPitchEndpoints(DefaultEndpoints):
    """Custom endpoints for BasicPitch service with service-specific health checks."""

    def health_endpoint(self) -> dict[str, str]:
        """Override health endpoint to include service status."""
        base_health = super().health_endpoint()
        if basicpitch_handler is None:
            base_health.update({"service_status": "error", "service_message": "Service not initialized"})
        else:
            base_health.update({"service_status": "ok", "service_message": "BasicPitch service is running"})
        return base_health

    def register_additional_endpoints(self, app: FastAPI) -> None:
        """Register service-specific endpoints."""

        @app.get("/health/service")
        async def service_health() -> dict[str, str]:
            """Dedicated service health endpoint."""
            if basicpitch_handler is None:
                return {"status": "error", "message": "Service not initialized"}
            return {"status": "ok", "message": "BasicPitch service is running"}


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    """Manage the lifespan of the BasicPitch service."""
    global basicpitch_handler

    logger.info("Starting BasicPitch service via FastAPI lifespan...")

    try:
        # Initialize the service
        basicpitch_handler = await initialize_basicpitch_service()
        logger.info("BasicPitch service initialized successfully")
        # Start the service in the background
        global background_task
        background_task = asyncio.create_task(start_basicpitch_service())
        yield

    except Exception as e:
        logger.error(f"Failed to start BasicPitch service: {e}")
        raise
    finally:
        logger.info("BasicPitch service shutdown complete")


app = FastAPI(lifespan=lifespan)

# Use the custom endpoint system
endpoints = BasicPitchEndpoints(service_name="basicpitch-service")
endpoints.register_endpoints(app)

# Optional: for local development
if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=5000)  # noqa: S104

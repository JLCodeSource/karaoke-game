import asyncio
import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from notes_service import initialize_notes_service, start_notes_service
from shared.utils.endpoints import DefaultEndpoints
from shared.utils.logger import logger

# Global handler for health checks
notes_handler = None
background_task = None  # Store reference to background task


class NotesEndpoints(DefaultEndpoints):
    """Custom endpoints for Notes service with service-specific health checks."""

    def health_endpoint(self) -> dict[str, str]:
        """Override health endpoint to include service status."""
        base_health = super().health_endpoint()
        if notes_handler is None:
            base_health.update({"service_status": "error", "service_message": "Service not initialized"})
        else:
            base_health.update({"service_status": "ok", "service_message": "Notes service is running"})
        return base_health

    def register_additional_endpoints(self, app: FastAPI) -> None:
        """Register service-specific endpoints."""

        @app.get("/health/service")
        async def service_health() -> dict[str, str]:
            """Dedicated service health endpoint."""
            if notes_handler is None:
                return {"status": "error", "message": "Service not initialized"}
            return {"status": "ok", "message": "Notes service is running"}


async def _stop_listener() -> None:
    """Cancel the background listener and wait for it to end."""
    if background_task is None:
        return
    background_task.cancel()
    try:
        await background_task
    except asyncio.CancelledError:
        logger.info("Notes listener stopped")
    except Exception:
        logger.exception("Notes listener had already failed")


async def _disconnect_clients() -> None:
    """Disconnect the handler's consumer and producer, one failing not skipping the other."""
    if notes_handler is None:
        return
    for client in (notes_handler.consumer, notes_handler.producer):
        try:
            await client.disconnect()
        except Exception:
            logger.exception("Failed to disconnect %s on shutdown", type(client).__name__)


async def shutdown() -> None:
    """Stop the background listener, then disconnect the handler's clients."""
    await _stop_listener()
    await _disconnect_clients()


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    """Manage the lifespan of the Notes service."""
    global notes_handler

    logger.info("Starting Notes service via FastAPI lifespan...")

    try:
        # Initialize the service
        notes_handler = await initialize_notes_service()
        logger.info("Notes service initialized successfully")
        # Start the service in the background
        global background_task
        background_task = asyncio.create_task(start_notes_service())
        yield

    except Exception:
        logger.exception("Failed to start Notes service")
        raise
    finally:
        await shutdown()
        logger.info("Notes service shutdown complete")


app = FastAPI(lifespan=lifespan)

# Use the custom endpoint system
endpoints = NotesEndpoints(service_name="notes-service")
endpoints.register_endpoints(app)

# Optional: for local development
if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "5000")))  # HOST=0.0.0.0 in the image

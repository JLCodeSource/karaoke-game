"""
Service management for the separation service.

This module handles the startup and management of the separation service
in background threads.
"""

import asyncio
import threading

from separation_service import start_separation_service
from shared.utils.logger import logger
from shutdown_utils import set_service_thread


def start_separation_service_background() -> None:
    """
    Start the separation service in a background thread.

    This function creates a daemon thread that runs the separation service
    asynchronously, allowing the main Flask application to continue running.
    """

    def run_service() -> None:
        """Run the separation service asynchronously."""
        try:
            asyncio.run(start_separation_service())
        except Exception as e:
            error_msg = str(e)
            # Suppress shutdown-related errors that are expected during process termination
            if "cannot schedule new futures after" in error_msg or "interpreter shutdown" in error_msg:
                logger.info("Service shutting down (expected during process termination)")
            else:
                logger.error(f"Error starting separation service: {e}")

    # Start service in daemon thread so it doesn't block Flask
    service_thread = threading.Thread(target=run_service, daemon=True, name="separation-service")
    set_service_thread(service_thread)
    service_thread.start()
    logger.info("Separation service started in background thread")

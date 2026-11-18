"""
Shutdown utilities for the separation service.

This module contains utilities for graceful shutdown handling,
logging suppression during shutdown, and service management.
"""

import atexit
import logging
import sys
import threading
import time
from typing import Any, TextIO

from shared.utils.logger import logger

# Global variable to track the service thread for shutdown
_service_thread: threading.Thread | None = None


class ShutdownErrorFilter(logging.Filter):
    """Filter out shutdown-related errors during process termination."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        return not (
            "cannot schedule new futures after" in message
            or "interpreter shutdown" in message
            or "I/O operation on closed file" in message
        )


class ShutdownStderrSuppressor:
    """Suppress stderr output during shutdown to prevent I/O errors."""

    _original_stderr = None
    _suppressed = False

    @classmethod
    def suppress(cls) -> None:
        """Start suppressing stderr."""
        if not cls._suppressed:
            cls._original_stderr = sys.stderr

            # Replace stderr with a dummy that ignores writes
            class DummyStderr:
                def write(self, *args: Any, **kwargs: Any) -> None:
                    pass

                def flush(self, *args: Any, **kwargs: Any) -> None:
                    pass

                def close(self, *args: Any, **kwargs: Any) -> None:
                    pass

                def fileno(self, *_args: Any, **_kwargs: Any) -> TextIO:
                    return -1  # type: ignore

            sys.stderr = DummyStderr()  # type: ignore
            cls._suppressed = True

    @classmethod
    def restore(cls) -> None:
        """Restore original stderr."""
        if cls._suppressed and cls._original_stderr:
            sys.stderr = cls._original_stderr
            cls._suppressed = False


def setup_logging_filters() -> None:
    """Set up logging filters to suppress shutdown-related errors."""
    # Add the filter to the shared logger
    shutdown_filter = ShutdownErrorFilter()
    logger.addFilter(shutdown_filter)


def get_service_thread() -> threading.Thread | None:
    """Get the current service thread."""
    return _service_thread


def set_service_thread(thread: threading.Thread) -> None:
    """Set the service thread."""
    global _service_thread
    _service_thread = thread


def shutdown_service() -> None:
    """Shutdown the separation service gracefully."""
    global _service_thread

    if _service_thread and _service_thread.is_alive():
        # Suppress stderr immediately to prevent I/O errors during shutdown
        ShutdownStderrSuppressor.suppress()

        logger.info("Shutting down separation service...")
        # For daemon threads, we don't need to wait - they'll be terminated automatically
        # The thread will be forcefully terminated when the main process exits
        logger.info("Service thread will be terminated automatically on process exit")


def signal_handler(signum: int, _: Any) -> None:
    """Handle shutdown signals."""
    logger.info(f"Received signal {signum}, shutting down...")
    shutdown_service()
    # Exit the process
    sys.exit(0)


def register_shutdown_handlers() -> None:
    """Register all shutdown handlers."""
    # Register shutdown handler
    atexit.register(shutdown_service)

    # Register signal handlers (only if not running under Gunicorn)
    # Gunicorn handles its own signals
    if __name__ != "__main__" or "gunicorn" not in sys.argv[0]:
        import signal

        signal.signal(signal.SIGTERM, signal_handler)
        signal.signal(signal.SIGINT, signal_handler)


def wait_for_service_shutdown(timeout: float = 1.0) -> None:
    """Wait for the service thread to complete shutdown (for testing)."""
    global _service_thread

    if _service_thread and _service_thread.is_alive():
        # Give the service thread a moment to shut down gracefully
        time.sleep(min(timeout, 0.1))
        # Note: Since it's a daemon thread, it will be terminated automatically
        # when the main process exits, but we wait briefly to allow graceful shutdown

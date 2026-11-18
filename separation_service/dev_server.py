"""
Development server utilities for the separation service.

This module handles development server startup and configuration.
"""

from flask import Flask

from shared.utils.logger import logger
from shutdown_utils import shutdown_service


def run_development_server(app: Flask) -> None:
    """
    Run the Flask development server with proper configuration and error handling.

    Args:
        app: Flask application instance
    """
    # For local development, run with Flask's development server
    host = app.config.get("HOST", "0.0.0.0")  # noqa: S104
    port = app.config.get("PORT", 5000)
    debug = app.config.get("DEBUG", False)

    logger.info(f"Starting development server on {host}:{port} (debug={debug})")
    try:
        app.run(host=host, port=port, debug=debug)
    except KeyboardInterrupt:
        logger.info("Shutting down gracefully...")
        shutdown_service()

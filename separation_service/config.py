"""
Configuration management for the separation service.

This module handles all configuration-related functionality,
including environment variable parsing and Flask app configuration.
"""

import os


def get_app_config() -> dict[str, str | int | bool | None]:
    """
    Get Flask application configuration from environment variables.

    Returns:
        Dictionary containing Flask app configuration
    """
    return {
        # Basic Flask config
        "DEBUG": os.getenv("FLASK_DEBUG", "False").lower() == "true",
        # Server config
        "HOST": os.getenv("HOST", "0.0.0.0"),  # noqa: S104
        "PORT": int(os.getenv("PORT", "5000")),
        # Service config
        "ENVIRONMENT": os.getenv("ENVIRONMENT", "production"),
    }


def get_config_status(app_config: dict[str, str | int | bool | None]) -> dict[str, str]:
    """
    Get configuration status for the /config endpoint.

    Args:
        app_config: Flask app configuration dictionary

    Returns:
        Dictionary with configuration status
    """
    return {
        "environment": str(app_config["ENVIRONMENT"]),
        "debug": str(app_config["DEBUG"]),
        "host": str(app_config["HOST"]),
        "port": str(app_config["PORT"]),
    }

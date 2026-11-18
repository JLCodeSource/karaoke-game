from flask import Flask

from config import get_app_config, get_config_status
from dev_server import run_development_server
from endpoints import register_basic_endpoints
from service_manager import start_separation_service_background
from shutdown_utils import register_shutdown_handlers, setup_logging_filters


def create_app(start_service: bool = True) -> Flask:  # noqa: FBT001, FBT002
    """
    Application factory for creating Flask app instances.

    This function creates and configures the Flask application,
    registers endpoints, and optionally starts the separation service.

    Args:
        start_service: Whether to start the separation service (default: True)
    """
    app = Flask(__name__)

    # Load configuration
    app_config = get_app_config()
    app.config.update(app_config)

    # Register endpoints
    register_basic_endpoints(app)

    # Start separation service in background thread (unless disabled for testing)
    if start_service:
        start_separation_service_background()

    @app.route("/config")
    def config_status() -> dict[str, str]:
        """Endpoint to check current configuration."""
        return get_config_status(app.config)

    return app


# Set up logging filters to suppress shutdown-related errors
setup_logging_filters()

# Create the application instance
app = create_app()

# Register shutdown handlers for graceful shutdown
register_shutdown_handlers()

# Development server support
if __name__ == "__main__":
    run_development_server(app)

# Explicitly export for mypy and Gunicorn
__all__ = ["app", "create_app", "register_basic_endpoints"]

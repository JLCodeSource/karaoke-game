"""
Default Endpoints Implementation for Microservices.

Provides a concrete implementation of BaseEndpoints with common functionality,
allowing services to easily register standard endpoints.
"""

from typing import Any

from fastapi import FastAPI
from fastapi.responses import PlainTextResponse

from shared.interfaces.base_endpoints import BaseEndpoints


class DefaultEndpoints(BaseEndpoints):
    """
    Default implementation of BaseEndpoints.

    Provides the same functionality as the original register_basic_endpoints function,
    but as a class that can be extended.
    """

    def register_endpoints(self, app: FastAPI) -> None:
        """
        Register all endpoints on the FastAPI application.

        This method registers the base endpoints and calls the hook
        for service-specific endpoints.
        """
        # Register base endpoints
        self._register_base_endpoints(app)

        # Register service-specific endpoints
        self.register_additional_endpoints(app)

    def _register_base_endpoints(self, app: FastAPI) -> None:
        """Register the common base endpoints."""

        # Health endpoint
        @app.get("/health")
        def health() -> dict[str, str]:
            return self.health_endpoint()

        # Metrics endpoint
        @app.get("/metrics", response_class=PlainTextResponse)
        def metrics() -> str:
            return self.metrics_endpoint()

        # Status endpoint
        @app.get("/status")
        def status() -> dict[str, str]:
            return self.status_endpoint()

        # Ready endpoint
        @app.get("/ready")
        def ready() -> dict[str, Any]:
            return self.ready_endpoint()

    def register_additional_endpoints(self, app: FastAPI) -> None:
        """No additional endpoints for the default implementation."""

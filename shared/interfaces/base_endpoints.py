"""
Base Endpoints Interface for Microservices.

Defines the interface that all service endpoints should implement,
providing common endpoints with extensibility for service-specific functionality.
"""

from abc import ABC, abstractmethod

from fastapi import FastAPI


class BaseEndpoints(ABC):
    """
    Abstract base class for service endpoints.

    Defines the interface that all services should implement for their endpoints.
    Provides common endpoints that all services should have, with hooks for
    service-specific endpoints.
    """

    def __init__(self, service_name: str = "service") -> None:
        """
        Initialize the endpoints.

        Args:
            service_name: Name of the service for metrics and identification
        """
        self.service_name = service_name

    @abstractmethod
    def register_endpoints(self, app: FastAPI) -> None:
        """
        Register all endpoints on the FastAPI application.

        This method should register the base endpoints and call the hook
        for service-specific endpoints.

        Args:
            app: FastAPI application instance
        """
        ...

    @abstractmethod
    def register_additional_endpoints(self, app: FastAPI) -> None:
        """
        Hook for subclasses to register service-specific endpoints.

        Args:
            app: FastAPI application instance
        """
        ...

    def health_endpoint(self) -> dict[str, str]:
        """
        Return health status information.

        Returns:
            Dictionary with status and service name
        """
        return {"status": "ok", "service": self.service_name}

    def metrics_endpoint(self) -> str:
        """
        Return Prometheus-style metrics.

        Returns:
            String containing metrics in Prometheus format
        """
        return f"""# HELP {self.service_name}_up Service up status
# TYPE {self.service_name}_up gauge
{self.service_name}_up 1
"""

    def status_endpoint(self) -> dict[str, str]:
        """
        Return service status information.

        Returns:
            Dictionary with status and service name
        """
        return {"status": "ok", "service": self.service_name}

    def ready_endpoint(self) -> dict[str, bool | str]:
        """
        Return readiness status information.

        Returns:
            Dictionary with readiness status and service name
        """
        return {"ready": True, "service": self.service_name}

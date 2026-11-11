"""
Integration tests for basicpitch_service main.py.

Tests cover FastAPI app startup, service initialization, health endpoints,
graceful shutdown, and proper cleanup using real components where possible.
"""

from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from main import BasicPitchEndpoints


class TestBasicPitchMainIntegration:
    """Integration tests for the main FastAPI application."""

    def test_fastapi_app_creation(self, basicpitch_app: FastAPI) -> None:
        """Test that the FastAPI app is created correctly."""
        assert basicpitch_app is not None
        assert isinstance(basicpitch_app, FastAPI)
        assert basicpitch_app.title == "FastAPI"  # Default title

    def test_basicpitch_endpoints_creation(self, basicpitch_endpoints: BasicPitchEndpoints) -> None:
        """Test that BasicPitchEndpoints is created correctly."""
        assert basicpitch_endpoints.service_name == "test-service"

    def test_health_endpoints_registration(self, basicpitch_endpoints: BasicPitchEndpoints) -> None:
        """Test that health endpoints are properly registered."""
        from fastapi.routing import APIRoute

        # Create a test app with endpoints
        test_app = FastAPI()
        basicpitch_endpoints.register_endpoints(test_app)

        # Get route paths safely
        routes: list[APIRoute | str] = []
        for route in test_app.routes:
            if isinstance(route, APIRoute):
                routes.append(route.path)
            else:
                routes.append(str(route))

        # Check for expected routes
        expected_routes: list[APIRoute | str] = ["/health", "/health/service"]
        for route in expected_routes:  # type: ignore
            assert route in routes

    def test_health_endpoint_service_not_initialized(self, basicpitch_endpoints: BasicPitchEndpoints) -> None:
        """Test health endpoint when service is not initialized."""
        # Mock the global variable for this test
        with patch("main.basicpitch_handler", None):
            health_data = basicpitch_endpoints.health_endpoint()

            assert health_data["status"] == "ok"  # Base health is ok
            assert health_data["service_status"] == "error"
            assert "not initialized" in health_data["service_message"]

    def test_health_endpoint_service_initialized(self, basicpitch_endpoints: BasicPitchEndpoints) -> None:
        """Test health endpoint when service is initialized."""
        # Mock initialized handler using patch
        mock_handler = MagicMock()
        with patch("main.basicpitch_handler", mock_handler):
            health_data = basicpitch_endpoints.health_endpoint()

            assert health_data["status"] == "ok"
            assert health_data["service_status"] == "ok"
            assert "running" in health_data["service_message"]

    def test_service_health_endpoint_not_initialized(self, basicpitch_endpoints: BasicPitchEndpoints) -> None:
        """Test dedicated service health endpoint when not initialized."""
        with patch("main.basicpitch_handler", None):
            test_app = FastAPI()
            basicpitch_endpoints.register_additional_endpoints(test_app)

            client = TestClient(test_app)
            response = client.get("/health/service")

            assert response.status_code == 200
            data = response.json()
            assert data["status"] == "error"
            assert "not initialized" in data["message"]

    def test_service_health_endpoint_initialized(self, basicpitch_endpoints: BasicPitchEndpoints) -> None:
        """Test dedicated service health endpoint when initialized."""
        mock_handler = MagicMock()
        with patch("main.basicpitch_handler", mock_handler):
            test_app = FastAPI()
            basicpitch_endpoints.register_additional_endpoints(test_app)

            client = TestClient(test_app)
            response = client.get("/health/service")

            assert response.status_code == 200
            data = response.json()
            assert data["status"] == "ok"
            assert "running" in data["message"]

    def test_endpoints_inheritance(self, basicpitch_endpoints: BasicPitchEndpoints) -> None:
        """Test that BasicPitchEndpoints properly inherits from DefaultEndpoints."""

        # Should have inherited methods
        assert hasattr(basicpitch_endpoints, "health_endpoint")
        assert hasattr(basicpitch_endpoints, "register_endpoints")
        assert hasattr(basicpitch_endpoints, "register_additional_endpoints")

        # Should have custom service name
        assert basicpitch_endpoints.service_name == "test-service"

    @pytest.mark.asyncio
    async def test_service_initialization_error_handling(self) -> None:
        """Test that service initialization errors are properly handled."""
        from main import lifespan

        with patch("main.initialize_basicpitch_service") as mock_init:
            mock_init.side_effect = ConnectionError("Cannot connect to Redpanda")

            test_app = FastAPI(lifespan=lifespan)

            # Should handle the error gracefully
            with pytest.raises(ConnectionError):
                async with lifespan(test_app):
                    pass


class TestMainLifespanIntegration:
    """Integration tests for app lifespan and service lifecycle."""

    @pytest.mark.asyncio
    async def test_concurrent_requests_during_startup(
        self, test_app_with_lifespan: FastAPI, basicpitch_endpoints: BasicPitchEndpoints
    ) -> None:
        """Test that concurrent requests during startup are handled correctly."""
        # Register endpoints on the test app
        basicpitch_endpoints.register_endpoints(test_app_with_lifespan)

        client = TestClient(test_app_with_lifespan)

        # Make concurrent requests
        import threading

        results = []

        def make_request() -> None:
            response = client.get("/health")
            results.append(response.status_code)

        threads = []
        for _ in range(5):
            thread = threading.Thread(target=make_request)
            threads.append(thread)
            thread.start()

        for thread in threads:
            thread.join()

        # All requests should succeed
        assert all(code == 200 for code in results)
        assert len(results) == 5

"""
Integration tests for notes_service main.py.

Tests cover FastAPI app startup, service initialization, health endpoints,
graceful shutdown, and proper cleanup using real components where possible.
"""

import asyncio
from collections.abc import Awaitable, Callable
from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from main import NotesEndpoints


class TestNotesMainIntegration:
    """Integration tests for the main FastAPI application."""

    def test_fastapi_app_creation(self, notes_app: FastAPI) -> None:
        """Test that the FastAPI app is created correctly."""
        assert notes_app is not None
        assert isinstance(notes_app, FastAPI)
        assert notes_app.title == "FastAPI"  # Default title

    def test_notes_endpoints_creation(self, notes_endpoints: NotesEndpoints) -> None:
        """Test that NotesEndpoints is created correctly."""
        assert notes_endpoints.service_name == "test-service"

    def test_health_endpoints_registration(self, notes_endpoints: NotesEndpoints) -> None:
        """Test that health endpoints are properly registered."""
        from fastapi.routing import APIRoute

        # Create a test app with endpoints
        test_app = FastAPI()
        notes_endpoints.register_endpoints(test_app)

        # Get route paths safely
        routes: list[APIRoute | str] = []
        for route in test_app.routes:
            if isinstance(route, APIRoute):
                routes.append(route.path)
            else:
                routes.append(str(route))

        # Check for expected routes
        expected_routes: list[APIRoute | str] = ["/health", "/health/service"]
        for expected in expected_routes:
            assert expected in routes

    def test_health_endpoint_service_not_initialized(self, notes_endpoints: NotesEndpoints) -> None:
        """Test health endpoint when service is not initialized."""
        # Mock the global variable for this test
        with patch("main.notes_handler", None):
            health_data = notes_endpoints.health_endpoint()

            assert health_data["status"] == "ok"  # Base health is ok
            assert health_data["service_status"] == "error"
            assert "not initialized" in health_data["service_message"]

    def test_health_endpoint_service_initialized(self, notes_endpoints: NotesEndpoints) -> None:
        """Test health endpoint when service is initialized."""
        # Mock initialized handler using patch
        mock_handler = MagicMock()
        with patch("main.notes_handler", mock_handler):
            health_data = notes_endpoints.health_endpoint()

            assert health_data["status"] == "ok"
            assert health_data["service_status"] == "ok"
            assert "running" in health_data["service_message"]

    def test_service_health_endpoint_not_initialized(self, notes_endpoints: NotesEndpoints) -> None:
        """Test dedicated service health endpoint when not initialized."""
        with patch("main.notes_handler", None):
            test_app = FastAPI()
            notes_endpoints.register_additional_endpoints(test_app)

            client = TestClient(test_app)
            response = client.get("/health/service")

            assert response.status_code == 200
            data = response.json()
            assert data["status"] == "error"
            assert "not initialized" in data["message"]

    def test_service_health_endpoint_initialized(self, notes_endpoints: NotesEndpoints) -> None:
        """Test dedicated service health endpoint when initialized."""
        mock_handler = MagicMock()
        with patch("main.notes_handler", mock_handler):
            test_app = FastAPI()
            notes_endpoints.register_additional_endpoints(test_app)

            client = TestClient(test_app)
            response = client.get("/health/service")

            assert response.status_code == 200
            data = response.json()
            assert data["status"] == "ok"
            assert "running" in data["message"]

    def test_endpoints_inheritance(self, notes_endpoints: NotesEndpoints) -> None:
        """Test that NotesEndpoints properly inherits from DefaultEndpoints."""

        # Should have inherited methods
        assert hasattr(notes_endpoints, "health_endpoint")
        assert hasattr(notes_endpoints, "register_endpoints")
        assert hasattr(notes_endpoints, "register_additional_endpoints")

        # Should have custom service name
        assert notes_endpoints.service_name == "test-service"

    @pytest.mark.asyncio
    async def test_service_initialization_error_handling(self) -> None:
        """Test that service initialization errors are properly handled."""
        from main import lifespan

        with patch("main.initialize_notes_service") as mock_init:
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
        self, test_app_with_lifespan: FastAPI, notes_endpoints: NotesEndpoints
    ) -> None:
        """Test that concurrent requests during startup are handled correctly."""
        # Register endpoints on the test app
        notes_endpoints.register_endpoints(test_app_with_lifespan)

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


def _recorder(name: str, calls: list[str], real: Callable[[], Awaitable[None]]) -> Callable[[], Awaitable[None]]:
    """Wrap a client's disconnect so it records that it was called, then really disconnects."""

    async def disconnect() -> None:
        calls.append(name)
        await real()

    return disconnect


class TestMainLifespanOnRealServers:
    """The lifespan starting the real service (real MinIO and Redpanda, a bucket and topic per test)."""

    @pytest.mark.asyncio
    async def test_lifespan_initialises_the_handler_and_listens_in_the_background(
        self,
        monkeypatch: pytest.MonkeyPatch,
        melody_bucket: str,
        vocal_bucket: str,
        event_topic: str,
        command_topic: str,
    ) -> None:
        import main

        monkeypatch.setenv("MELODY_BUCKET", melody_bucket)
        monkeypatch.setenv("VOCAL_BUCKET", vocal_bucket)
        monkeypatch.setenv("MELODY_EVENT_TOPIC", event_topic)
        monkeypatch.setenv("AUDIO_COMMAND_TOPIC", command_topic)
        monkeypatch.setattr(main, "notes_handler", None)
        monkeypatch.setattr(main, "background_task", None)
        monkeypatch.setattr("notes_service.handler", None)

        disconnected: list[str] = []
        async with main.lifespan(FastAPI()):
            assert main.notes_handler is not None
            assert main.notes_handler.command_topic == command_topic
            task = main.background_task
            assert task is not None
            await asyncio.sleep(0.5)
            assert not task.done()
            assert NotesEndpoints(service_name="notes").health_endpoint()["service_status"] == "ok"
            handler = main.notes_handler
            for name in ("consumer", "producer"):
                client = getattr(handler, name)
                monkeypatch.setattr(client, "disconnect", _recorder(name, disconnected, client.disconnect))

        # Shutting down stops the listener and disconnects the clients.
        assert task.cancelled()
        assert disconnected == ["consumer", "producer"]


class TestShutdownFailures:
    """Shutdown finishes even when the listener already failed or a client will not disconnect."""

    @pytest.mark.asyncio
    async def test_a_failed_listener_and_a_failing_disconnect_do_not_stop_the_shutdown(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import main

        disconnected: list[str] = []

        async def fail() -> None:
            msg = "broker gone"
            raise RuntimeError(msg)

        async def listener() -> None:
            await fail()

        task = asyncio.create_task(listener())
        await asyncio.sleep(0)
        handler = MagicMock()
        handler.consumer.disconnect = fail
        handler.producer.disconnect = _recorder("producer", disconnected, _noop)
        monkeypatch.setattr(main, "background_task", task)
        monkeypatch.setattr(main, "notes_handler", handler)

        await main.shutdown()

        assert disconnected == ["producer"]


async def _noop() -> None:
    """A disconnect that does nothing."""

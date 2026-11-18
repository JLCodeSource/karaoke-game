import pytest
from flask import Flask
from flask.testing import FlaskClient

from main import create_app


@pytest.fixture
def app() -> Flask:
    """Create a test application using the application factory."""
    # Create app with test configuration and disable service startup
    test_app = create_app(start_service=False)
    test_app.config.update(
        TESTING=True,
        DEBUG=False,
        ENVIRONMENT="test",
    )
    return test_app


@pytest.fixture
def client(app: Flask) -> FlaskClient:
    return app.test_client()


def test_health_endpoint(client: FlaskClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    data = response.get_json()
    assert data["status"] == "ok"
    assert data["service"] == "separation-service"


def test_metrics_endpoint(client: FlaskClient) -> None:
    response = client.get("/metrics")
    assert response.status_code == 200
    assert "separation-service" in response.get_data(as_text=True)
    assert "HELP separation-service_up" in response.get_data(as_text=True)


def test_status_endpoint(client: FlaskClient) -> None:
    response = client.get("/status")
    assert response.status_code == 200
    data = response.get_json()
    # In tests, service is not running, so status should indicate that
    assert data["status"] == "separation_service not running"
    assert data["service"] == "separation-service"


def test_ready_endpoint(client: FlaskClient) -> None:
    response = client.get("/ready")
    assert response.status_code == 200
    data = response.get_json()
    assert data["ready"] is True
    assert data["service"] == "separation-service"


def test_status_endpoint_with_running_service(client: FlaskClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that /status returns 'ok' when the service is running (handler is not None)."""
    # Mock the handler to simulate service running
    mock_handler = object()  # Simple mock object
    monkeypatch.setattr("endpoints.handler", mock_handler)

    response = client.get("/status")
    assert response.status_code == 200
    data = response.get_json()
    assert data["status"] == "ok"
    assert data["service"] == "separation-service"


def test_config_endpoint(client: FlaskClient) -> None:
    """Test the /config endpoint returns configuration info."""
    response = client.get("/config")
    assert response.status_code == 200
    data = response.get_json()
    assert "environment" in data
    assert "debug" in data
    assert "host" in data
    assert "port" in data


def test_application_factory() -> None:
    """Test that the application factory creates a properly configured app."""
    app = create_app()

    # Check that it's a Flask app
    assert app is not None
    assert hasattr(app, "config")

    # Check that endpoints are registered
    with app.test_client() as client:
        response = client.get("/health")
        assert response.status_code == 200

        response = client.get("/status")
        assert response.status_code == 200

        response = client.get("/config")
        assert response.status_code == 200

    # Wait for service thread to complete before test ends
    from shutdown_utils import wait_for_service_shutdown

    wait_for_service_shutdown()

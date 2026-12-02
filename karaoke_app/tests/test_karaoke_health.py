from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


def test_health_endpoint() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["service"] == "karaoke-app"


def test_public_health_has_only_the_allowed_keys() -> None:
    assert set(client.get("/health").json()) == {"status", "service"}


def test_metrics_endpoint() -> None:
    response = client.get("/metrics")
    assert response.status_code == 200
    assert "karaoke-app" in response.text
    assert "HELP karaoke-app_up" in response.text


def test_status_endpoint() -> None:
    response = client.get("/status")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["service"] == "karaoke-app"


def test_ready_endpoint() -> None:
    response = client.get("/ready")
    assert response.status_code == 200
    data = response.json()
    assert data["ready"] is True
    assert data["service"] == "karaoke-app"

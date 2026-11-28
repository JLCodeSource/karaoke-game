"""The separation service's HTTP endpoints (the command loop is left off)."""

from collections.abc import Iterator

import pytest
import torch
from fastapi.testclient import TestClient

from main import create_app


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(create_app(start_service=False)) as test_client:
        yield test_client


def test_health_endpoint(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json().items() >= {"status": "ok", "service": "separation-service"}.items()  # plus the device fields


def test_metrics_endpoint(client: TestClient) -> None:
    response = client.get("/metrics")
    assert response.status_code == 200
    assert "HELP separation-service_up" in response.text
    assert "separation-service_up 0" in response.text  # not running in tests


def test_status_endpoint(client: TestClient) -> None:
    data = client.get("/status").json()
    assert data == {"status": "separation_service not running", "service": "separation-service"}


def test_ready_endpoint(client: TestClient) -> None:
    data = client.get("/ready").json()
    assert data["ready"] is True
    assert data["service"] == "separation-service"


def test_status_and_metrics_when_the_service_is_running(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("separation_service.handler", object())
    assert client.get("/status").json() == {"status": "ok", "service": "separation-service"}
    assert "separation-service_up 1" in client.get("/metrics").text


def test_the_command_loop_starts_and_stops_with_the_app(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    events: list[str] = []

    async def fake_start() -> None:
        events.append("started")
        await asyncio.Event().wait()  # runs until cancelled

    async def fake_cleanup() -> None:
        events.append("cleaned up")

    monkeypatch.setattr("separation_service.start_separation_service", fake_start)
    monkeypatch.setattr("separation_service.cleanup_separation_service", fake_cleanup)
    with TestClient(create_app()) as client:
        assert client.get("/health").status_code == 200
    assert events == ["started", "cleaned up"]


def test_a_failing_command_loop_is_retried_with_cleanup(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio
    import time

    import main

    attempts: list[int] = []
    cleanups: list[int] = []

    async def flaky() -> None:
        attempts.append(1)
        if len(attempts) < 3:
            msg = "broker unreachable"
            raise RuntimeError(msg)
        await asyncio.Event().wait()  # third time lucky: runs until shutdown

    async def cleanup() -> None:
        cleanups.append(1)

    monkeypatch.setattr("separation_service.start_separation_service", flaky)
    monkeypatch.setattr("separation_service.cleanup_separation_service", cleanup)
    monkeypatch.setattr(main, "RETRY_FIRST_SECONDS", 0.01)
    with TestClient(create_app()) as client:
        deadline = time.monotonic() + 5
        while len(attempts) < 3 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert client.get("/health").status_code == 200  # up throughout
    assert len(attempts) == 3
    assert len(cleanups) == 3  # after each of the two failures, and at shutdown


def test_health_reports_the_cuda_device(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(torch.cuda, "is_available", lambda: True)
    monkeypatch.setattr(torch.cuda, "get_device_name", lambda _index=0: "Fake RTX 9000")
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert (body["device"], body["cuda_available"], body["gpu_name"]) == ("cuda", "true", "Fake RTX 9000")


def test_health_reports_the_cpu_when_cuda_is_missing(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    body = client.get("/health").json()
    assert body["status"] == "ok"  # still healthy: the service works, only slowly
    assert (body["device"], body["cuda_available"], body["gpu_name"]) == ("cpu", "false", "")

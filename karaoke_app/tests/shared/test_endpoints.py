from fastapi import FastAPI
from fastapi.testclient import TestClient

from shared.utils.endpoints import DefaultEndpoints


def make_client(name: str = "demo") -> TestClient:
    app = FastAPI()
    DefaultEndpoints(service_name=name).register_endpoints(app)
    return TestClient(app)


def test_health_status_and_ready() -> None:
    client = make_client("demo")
    assert client.get("/health").json() == {"status": "ok", "service": "demo"}
    assert client.get("/status").json() == {"status": "ok", "service": "demo"}
    assert client.get("/ready").json() == {"ready": True, "service": "demo"}


def test_metrics_are_prometheus_text() -> None:
    body = make_client("demo").get("/metrics").text
    assert "# TYPE demo_up gauge" in body
    assert "demo_up 1" in body


def test_additional_endpoints_hook() -> None:
    class Custom(DefaultEndpoints):
        def register_additional_endpoints(self, app: FastAPI) -> None:
            @app.get("/extra")
            def extra() -> dict[str, str]:
                return {"extra": self.service_name}

    app = FastAPI()
    Custom(service_name="custom").register_endpoints(app)
    assert TestClient(app).get("/extra").json() == {"extra": "custom"}

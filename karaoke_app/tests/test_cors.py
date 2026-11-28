"""Cross-origin preflight: every method the API's routes use must be allowed, for the configured origins only."""

import httpx2
import pytest
from fastapi.testclient import TestClient

from main import app
from settings import get_settings

ORIGIN = get_settings().cors_origins[0]
HTTP_METHODS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}


def _route_methods() -> list[tuple[str, str]]:
    """Every (path, METHOD) the app serves, read from its OpenAPI schema so included routers are covered."""
    paths: dict[str, dict[str, object]] = app.openapi()["paths"]
    return sorted((path, method.upper()) for path, item in paths.items() for method in item if method in HTTP_METHODS)


def _preflight(client: TestClient, path: str, method: str, origin: str = ORIGIN) -> httpx2.Response:
    """The browser's OPTIONS check before a cross-origin ``method`` request to ``path``."""
    return client.options(
        path,
        headers={"Origin": origin, "Access-Control-Request-Method": method, "Access-Control-Request-Headers": "x-api-key"},
    )


def test_the_api_has_put_and_delete_routes() -> None:
    assert {"PUT", "DELETE"} <= {method for _, method in _route_methods()}


@pytest.mark.parametrize(("path", "method"), _route_methods())
def test_preflight_succeeds_for_every_route_method(path: str, method: str) -> None:
    response = _preflight(TestClient(app), path, method)
    assert response.status_code == 200, f"{method} {path}: {response.text}"
    assert response.headers["access-control-allow-origin"] == ORIGIN


def test_preflight_from_an_unlisted_origin_is_refused() -> None:
    response = _preflight(TestClient(app), "/health", "PUT", origin="http://evil.example")
    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


def test_methods_are_not_widened_beyond_the_routes() -> None:
    used = {method for _, method in _route_methods()}
    allowed = _preflight(TestClient(app), "/health", "GET").headers["access-control-allow-methods"]
    assert set(allowed.split(", ")) == used

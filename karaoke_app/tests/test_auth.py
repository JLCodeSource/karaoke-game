"""require_api_key on a minimal app, independent of the real routes."""

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from auth import require_api_key


@pytest.fixture
def protected() -> TestClient:
    app = FastAPI()

    @app.post("/protected", dependencies=[Depends(require_api_key)])
    def protected_route() -> dict[str, bool]:
        return {"ok": True}

    return TestClient(app)


def test_the_right_key_is_accepted(protected: TestClient, auth: dict[str, str]) -> None:
    assert protected.post("/protected", headers=auth).json() == {"ok": True}


def test_missing_and_wrong_keys_are_refused(protected: TestClient) -> None:
    assert protected.post("/protected").status_code == 401
    assert protected.post("/protected", headers={"X-API-Key": "nope"}).status_code == 401
    assert protected.post("/protected", headers={"X-API-Key": ""}).status_code == 401


def test_without_a_configured_key_the_route_is_disabled(protected: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("KARAOKE_API_KEY")
    response = protected.post("/protected", headers={"X-API-Key": "anything"})
    assert response.status_code == 503
    monkeypatch.setenv("KARAOKE_API_KEY", "")
    assert protected.post("/protected", headers={"X-API-Key": ""}).status_code == 503

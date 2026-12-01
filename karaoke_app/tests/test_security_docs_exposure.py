"""The interactive API docs are off unless a development setting turns them on (karaoke-security-docs-exposure)."""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main
from settings import get_settings

DOC_PATHS = ("/docs", "/redoc", "/openapi.json")
COMPOSE = Path(__file__).resolve().parents[2] / "docker-compose.yml"


def test_the_docs_are_off_by_default() -> None:
    assert get_settings().api_docs is False


@pytest.mark.parametrize("value", ["1", "true", "yes", "on"])
def test_the_docs_switch_turns_on(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("API_DOCS", value)
    assert get_settings().api_docs is True


@pytest.mark.parametrize("value", ["", "0", "false", "off", "no"])
def test_other_values_leave_the_docs_off(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("API_DOCS", value)
    assert get_settings().api_docs is False


@pytest.mark.parametrize("path", DOC_PATHS)
def test_an_app_made_with_docs_off_does_not_serve_them(path: str) -> None:
    assert TestClient(main.make_app(api_docs=False)).get(path).status_code == 404


@pytest.mark.parametrize("path", DOC_PATHS)
def test_an_app_made_with_docs_on_serves_them(path: str) -> None:
    assert TestClient(main.make_app(api_docs=True)).get(path).status_code == 200


@pytest.mark.parametrize("path", DOC_PATHS)
def test_the_running_app_does_not_serve_them(path: str) -> None:
    assert TestClient(main.app).get(path).status_code == 404


def test_the_schema_is_still_available_to_tests_without_the_url() -> None:
    assert "/api/v1/queue" in main.app.openapi()["paths"]


def test_docker_compose_leaves_the_docs_off_by_default() -> None:
    values = re.findall(r"API_DOCS=(\S+)", COMPOSE.read_text())
    assert values == ["${API_DOCS:-0}"]

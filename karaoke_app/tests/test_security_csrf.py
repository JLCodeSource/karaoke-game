"""Requests a page on another site could send (karaoke-security-csrf-no-origin, karaoke-security-music-enrich-csrf).

``same_origin`` refuses a state-changing request when the browser says it comes from another site: an ``Origin`` that
names another host or is ``null``, or ``Sec-Fetch-Site: cross-site``. A request with neither header (curl, scripts,
the batch runner) still passes, as do the game's own pages.
"""

import pytest
from fastapi import APIRouter
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

import main
from players_routes import same_origin

ENRICH_BODY = {"path": "a.mp3"}


def test_a_request_with_no_origin_and_no_fetch_metadata_passes(client: TestClient) -> None:
    # 404: the music folder is not set here, so the request got past the guard to the handler
    assert client.post("/api/v1/music/enrich", json=ENRICH_BODY).status_code == 404


@pytest.mark.parametrize("site", ["same-origin", "same-site", "none"])
def test_a_request_the_browser_calls_not_cross_site_passes(client: TestClient, site: str) -> None:
    assert client.post("/api/v1/queue/next", headers={"Sec-Fetch-Site": site}).status_code == 503


def test_a_cross_site_request_is_refused_even_with_no_origin(client: TestClient) -> None:
    response = client.post("/api/v1/queue/next", headers={"Sec-Fetch-Site": "cross-site"})
    assert response.status_code == 403


def test_origin_null_is_refused(client: TestClient) -> None:
    assert client.post("/api/v1/queue/next", headers={"Origin": "null"}).status_code == 403


def test_the_games_own_origin_passes(client: TestClient) -> None:
    headers = {"Origin": "http://testserver", "Sec-Fetch-Site": "same-origin"}
    assert client.post("/api/v1/queue/next", headers=headers).status_code == 503


def test_another_sites_page_cannot_start_lookups(client: TestClient) -> None:
    response = client.post("/api/v1/music/enrich", json=ENRICH_BODY, headers={"Origin": "http://evil.example"})
    assert response.status_code == 403


def _calls(dependant: Dependant) -> set[object]:
    found: set[object] = set()
    for sub in dependant.dependencies:
        found |= {sub.call} | _calls(sub)
    return found


def guarded_routes() -> list[tuple[str, str]]:
    """Every (method, path) in the app with ``same_origin`` among its dependencies."""
    routers = [router for router in vars(main).values() if isinstance(router, APIRouter)]
    routes = [*main.app.routes, *(route for router in routers for route in router.routes)]
    return sorted(
        {
            (method, route.path)
            for route in routes
            if isinstance(route, APIRoute) and same_origin in _calls(route.dependant)
            for method in route.methods or ()
        }
    )


def test_the_walk_finds_the_guarded_routes() -> None:
    found = guarded_routes()
    assert len(found) >= 20  # a walk that finds nothing would pass the test below for the wrong reason
    assert ("POST", "/api/v1/queue") in found
    assert ("POST", "/api/v1/music/enrich") in found


@pytest.mark.parametrize(("method", "path"), guarded_routes())
def test_every_guarded_route_refuses_a_cross_site_request(client: TestClient, method: str, path: str) -> None:
    filled = path.replace("{entry_id}", "abc").replace("{row_id}", "abc").replace("{recording_id}", "abc")
    response = client.request(method, filled, headers={"Sec-Fetch-Site": "cross-site"})
    assert response.status_code == 403

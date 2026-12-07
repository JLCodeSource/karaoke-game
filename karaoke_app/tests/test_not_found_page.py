"""An address the game does not have gets the player's own 404 page, not a bare "Not Found" (karaoke-frontend.13)."""

from fastapi.testclient import TestClient


def test_a_missing_page_gets_the_not_found_page(client: TestClient) -> None:
    response = client.get("/no-such-page.html")
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("text/html")
    assert "<h1>Page not found</h1>" in response.text


def test_a_missing_page_deeper_down_gets_it_too(client: TestClient) -> None:
    response = client.get("/songs-old/some/thing")
    assert response.status_code == 404
    assert "<h1>Page not found</h1>" in response.text

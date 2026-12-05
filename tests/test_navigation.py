"""One way around the app (design audit X1): a home page, a shared header, links between a song's pages, a 404 page.

The server serves ``index.html`` at ``/``, so that is the home. It leads to the five things people come to do. The
upload form that used to live there is ``add.html``.
"""

import re

import pytest

from tests.frontend_support import PAGES

# Where the home page leads, by the page each card opens.
HOME_DESTINATIONS = {
    "player.html": "Sing now",
    "tv.html": "Start a night",
    "add.html": "Add a song",
    "music.html": "Your music",
    "account.html": "Account",
}


def _links(html: str) -> list[str]:
    return re.findall(r'<a[^>]*\bhref="([^"#?]+)', html)


def test_the_home_page_leads_to_each_main_task() -> None:
    home = PAGES["index.html"]
    assert "<title>Karaoke</title>" in home
    links = _links(home.split("<main", 1)[-1])
    for href, words in HOME_DESTINATIONS.items():
        assert href in links, f"the home page has no link to {href}"
        assert re.search(r'<a[^>]*href="' + re.escape(href) + r'"[^>]*>[^<]*<strong>' + re.escape(words), home), (
            f"the {href} card is not headed {words!r}"
        )


@pytest.mark.parametrize("element_id", ["song-form", "api-key", "title", "audio", "submit"])
def test_the_upload_form_lives_on_the_add_page(element_id: str) -> None:
    add = PAGES.get("add.html", "")
    assert f'id="{element_id}"' in add, f"add.html has no #{element_id}"
    assert f'id="{element_id}"' not in PAGES["index.html"], f"the home page still has #{element_id}"


def test_the_add_page_runs_the_upload_script() -> None:
    assert '<script type="module" src="js/entry.js"></script>' in PAGES.get("add.html", "")

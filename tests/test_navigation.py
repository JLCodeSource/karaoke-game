"""One way around the app (design audit X1): a home page, a shared header, links between a song's pages, a 404 page.

The server serves ``index.html`` at ``/``, so that is the home: the song library. The upload form that used to live
there is ``add.html``.
"""

import re

import pytest

from tests.frontend_support import PAGES

# What the home page, the song library, has: the controls its script reads, and where else songs come from.
LIBRARY_IDS = [
    "search",
    "tab-ready",
    "tab-pool",
    "queue-list",
    "has-lyrics",
    "has-pitch",
    "library-rows",
    "process-selected",
    "select-all",
    "status",
]
LIBRARY_LINKS = ["add.html", "music.html"]  # uploading and managing the music folders stay one click away


def _links(html: str) -> list[str]:
    return re.findall(r'<a[^>]*\bhref="([^"#?]+)', html)


def _main_links(html: str) -> list[str]:
    """The links in the page's <main>, not its header."""
    return _links(html.split("<main", 1)[-1])


def test_the_home_page_is_the_song_library() -> None:
    home = PAGES["index.html"]
    assert "<title>Library · Karaoke Knight</title>" in home
    assert "<h1>Song library</h1>" in home
    assert '<script type="module" src="js/home-page.js"></script>' in home
    for element_id in LIBRARY_IDS:
        assert f'id="{element_id}"' in home, f"the library has no #{element_id}"
    links = _main_links(home)
    for href in LIBRARY_LINKS:
        assert href in links, f"the library has no link to {href}"


@pytest.mark.parametrize("element_id", ["song-form", "host-note", "title", "audio", "submit"])
def test_the_upload_form_lives_on_the_add_page(element_id: str) -> None:
    add = PAGES["add.html"]
    assert f'id="{element_id}"' in add, f"add.html has no #{element_id}"
    assert f'id="{element_id}"' not in PAGES["index.html"], f"the home page still has #{element_id}"


def test_the_add_page_runs_the_upload_script() -> None:
    assert '<script type="module" src="js/entry.js"></script>' in PAGES["add.html"]


# The desktop pages, which share one header; the TV, remote, phone and share-link pages are screens of their own.
DESKTOP_PAGES = [
    "index.html",
    "add.html",
    "player.html",
    "music.html",
    "melody.html",
    "lyrics.html",
    "lab.html",
    "recordings.html",
    "account.html",
    "welcome.html",
    "admin.html",
]
# The places site-header.js draws (docs/design/one-app.md); each page's own markup says the same, so nothing changes
# under the reader when the script runs.
NAV = ["./", "tv.html", "account.html"]
# The place a page belongs to, when it belongs to one.
PLACE_OF = {"index.html": "./", "player.html": "tv.html", "account.html": "account.html"}


def _header(html: str) -> str:
    match = re.search(r'<header class="site-header">(.*?)</header>', html, re.S)
    assert match, "no site header"
    return match.group(1)


@pytest.mark.parametrize("name", DESKTOP_PAGES)
def test_each_desktop_page_opens_with_the_shared_header(name: str) -> None:
    html = PAGES[name]
    assert html.split("<body", 1)[1].split(">", 1)[1].lstrip().startswith('<header class="site-header">'), (
        f"{name} does not start its body with the site header"
    )
    header = _header(html)
    assert re.search(r'<a class="site-name" href="\./"', header), f"{name}: the header's name does not lead home"
    nav = re.search(r'<nav aria-label="Main">(.*?)</nav>', header, re.S)
    assert nav, f"{name}: the header has no main nav"
    assert _links(nav.group(1)) == NAV, f"{name}: the nav links {_links(nav.group(1))}, want {NAV}"


@pytest.mark.parametrize("name", DESKTOP_PAGES)
def test_the_header_marks_the_page_you_are_on(name: str) -> None:
    current = re.findall(r'<a[^>]*href="([^"]+)"[^>]*aria-current="page"', _header(PAGES[name]))
    want = [PLACE_OF[name]] if name in PLACE_OF else []
    assert current == want, f"{name}: aria-current on {current}, want {want}"


@pytest.mark.parametrize("name", DESKTOP_PAGES)
def test_no_page_has_its_own_back_to_the_player_link(name: str) -> None:
    assert not re.search(r">\s*(Back to|To) the player\s*<", PAGES[name]), f"{name} still has its own player link"


@pytest.mark.parametrize("name", DESKTOP_PAGES)
def test_the_header_has_a_place_for_who_is_signed_in(name: str) -> None:
    html = PAGES[name]
    assert '<span id="site-who" class="site-who" hidden></span>' in _header(html), f"{name}: no signed-in slot"
    assert '<script type="module" src="js/site-header.js"></script>' in html, f"{name} does not load the header"


GUIDE_IDS = [
    "guide-status",
    "step-host",
    "step-music",
    "step-songs",
    "step-sing",
    "host-new",
    "host-signin",
    "music-mount",
    "music-pick",
    "songs-go",
    "pick-list",
    "pick-all",
    "pick-empty",
    "pick-status",
    "songs-note",
]


def test_the_library_points_at_the_first_run_guide() -> None:
    home = PAGES["index.html"]
    assert 'id="first-run"' in home
    assert 'id="first-run-text"' in home
    assert '<script type="module" src="js/first-run-banner-page.js"></script>' in home
    assert "welcome.html" in _main_links(home)


def test_the_first_run_guide_has_every_element_its_script_draws() -> None:
    guide = PAGES["welcome.html"]
    assert '<script type="module" src="js/welcome-page.js"></script>' in guide
    for element_id in GUIDE_IDS:
        assert f'id="{element_id}"' in guide, f"the guide has no #{element_id}"


def test_the_first_run_guide_names_the_setting_and_leads_on() -> None:
    guide = PAGES["welcome.html"]
    for word in ["MUSIC_HOST_ROOT", "restart", "host_cli grant"]:
        assert word in guide, f"the guide never says {word}"
    for href in ["account.html", "./", "player.html", "music.html"]:
        assert href in _main_links(guide), f"the guide has no link to {href}"


def test_the_account_form_states_the_password_rule_up_front() -> None:
    account = PAGES["account.html"]
    field = re.search(r'<input id="password"[^>]*>', account)
    assert field, "no password field"
    assert 'minlength="10"' in field.group(0)
    assert 'aria-describedby="password-hint"' in field.group(0)
    assert re.search(r'<p id="password-hint" class="hint">[^<]*at least 10 characters', account)


def test_the_guide_gives_the_exact_command_for_the_first_host() -> None:
    guide = PAGES["welcome.html"]
    assert "docker compose exec karaoke-app /app/.venv/bin/python -m host_cli grant &lt;your name&gt;" in guide
    assert "authenticator app" in guide.split('id="host-new"', 1)[1].split("</ol>", 1)[0]


def test_the_music_page_explains_why_a_visitor_cannot_choose_folders() -> None:
    music = PAGES["music.html"]
    for element_id in ["folder-signin", "folder-signin-text", "folder-signin-link"]:
        assert f'id="{element_id}"' in music, f"music.html has no #{element_id}"


def test_the_library_names_its_link_to_the_music_folders() -> None:
    assert re.search(r'<a id="manage-folders" href="music.html"', PAGES["index.html"])


def test_the_not_found_page_leads_back_into_the_app() -> None:
    page = PAGES.get("404.html", "")
    assert "<title>Page not found · Karaoke Knight</title>" in page
    assert re.search(r"<h1>Page not found</h1>", page)
    # served at whatever address was missing, so every link and asset is from the root
    assert re.findall(r'href="([^"]+)"', page) == [
        "/favicon.ico",
        "/favicon.svg",
        "/apple-touch-icon.png",
        "/manifest.webmanifest",
        "/css/tokens.css",
        "/css/ui.css",
        "/css/404.css",
        "/",
        "/player.html",
        "/music.html",
    ]


@pytest.mark.parametrize("name", sorted(PAGES))
def test_no_page_has_an_inline_event_handler(name: str) -> None:
    """The page policy (frontend/e2e/csp.txt) has no 'unsafe-inline' scripts: an onclick="..." attribute is blocked."""
    assert not re.search(r"<[^>]+\son[a-z]+\s*=", PAGES[name]), f"{name} has an inline event handler"

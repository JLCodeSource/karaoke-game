"""Outbound fetches are confined to known hosts, capped in redirects, size and time (mock transport: no network)."""

import httpx
import pytest

from lookups import MAX_REDIRECTS, OutboundBlocked, safe_get

OK = httpx.Response(200, content=b"ok")


def client_for(routes: dict[str, httpx.Response]) -> tuple[httpx.AsyncClient, list[str]]:
    """A client whose transport answers by URL (404 for any other), and the URLs it was asked for."""
    asked: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        return routes.get(str(request.url), httpx.Response(404))

    return httpx.AsyncClient(transport=httpx.MockTransport(handle), follow_redirects=True), asked


def redirect(to: str) -> httpx.Response:
    return httpx.Response(302, headers={"location": to})


@pytest.mark.parametrize(
    "url",
    [
        "https://lrclib.net/api/search",
        "https://musicbrainz.org/ws/2/recording",
        "https://coverartarchive.org/release/abc/front-250",
        "https://archive.org/download/x/front.jpg",
        "https://ia800000.us.archive.org/1/items/x/front.jpg",
    ],
)
@pytest.mark.asyncio
async def test_allow_listed_hosts_are_fetched(url: str) -> None:
    client, asked = client_for({url: OK})
    assert (await safe_get(client, url)).content == b"ok"
    assert asked == [url]


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/steal",
        "https://lrclib.net.evil.example/api",  # allowed name only as a prefix
        "https://notarchive.org/x",  # allowed name only as a suffix of a label
        "http://lrclib.net/api/search",  # plain http
        "ftp://lrclib.net/api/search",
        "https://user@evil.example@lrclib.net/",  # userinfo tricks
        "https://127.0.0.1/",
        "https://localhost/",
        "https://[::1]/",
        "https://169.254.169.254/latest/meta-data/",
        "https://10.1.2.3/",
        "https://172.16.0.9/",
        "https://192.168.1.1/",
        "https://[fc00::1]/",
        "https://[fd12:3456::1]/",
    ],
)
@pytest.mark.asyncio
async def test_a_url_off_the_allow_list_is_refused_before_any_request(url: str) -> None:
    client, asked = client_for({})
    with pytest.raises(OutboundBlocked):
        await safe_get(client, url)
    assert asked == []


@pytest.mark.parametrize(
    "target",
    [
        "http://127.0.0.1/admin",
        "https://localhost/admin",
        "https://[::1]/admin",
        "https://169.254.169.254/latest/meta-data/",
        "https://10.0.0.5/x",
        "https://172.31.255.1/x",
        "https://192.168.0.10/x",
        "https://[fc00::5]/x",
        "https://public.example/x",  # a public host that is not on the list
    ],
)
@pytest.mark.asyncio
async def test_a_redirect_into_a_private_or_unlisted_host_is_not_followed(target: str) -> None:
    start = "https://coverartarchive.org/release/abc/front-250"
    client, asked = client_for({start: redirect(target)})
    with pytest.raises(OutboundBlocked):
        await safe_get(client, start)
    assert asked == [start]  # the second hop was never requested


@pytest.mark.asyncio
async def test_a_redirect_to_another_allowed_host_is_followed() -> None:
    start = "https://coverartarchive.org/release/abc/front-250"
    mid = "https://archive.org/download/x/front.jpg"
    end = "https://ia800000.us.archive.org/1/items/x/front.jpg"
    client, asked = client_for({start: redirect(mid), mid: redirect(end), end: OK})
    assert (await safe_get(client, start)).content == b"ok"
    assert asked == [start, mid, end]


@pytest.mark.asyncio
async def test_redirects_are_capped() -> None:
    hops = [f"https://archive.org/hop/{i}" for i in range(MAX_REDIRECTS + 2)]
    routes = {hops[i]: redirect(hops[i + 1]) for i in range(len(hops) - 1)}
    routes[hops[-1]] = OK
    client, asked = client_for(routes)
    with pytest.raises(OutboundBlocked):
        await safe_get(client, hops[0])
    assert len(asked) == MAX_REDIRECTS + 1


@pytest.mark.asyncio
async def test_a_chain_of_exactly_the_cap_still_arrives() -> None:
    hops = [f"https://archive.org/hop/{i}" for i in range(MAX_REDIRECTS + 1)]
    routes = {hops[i]: redirect(hops[i + 1]) for i in range(len(hops) - 1)}
    routes[hops[-1]] = OK
    client, _ = client_for(routes)
    assert (await safe_get(client, hops[0])).content == b"ok"

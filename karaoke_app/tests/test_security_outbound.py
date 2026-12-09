"""Outbound fetches are confined to known hosts, capped in redirects, size and time (mock transport: no network)."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest

import lookups
import music_routes
from lookups import MAX_REDIRECTS, OutboundBlocked, find_lyrics, safe_get
from music_scan import MusicScanner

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
        "https://api.acoustid.org/v2/lookup",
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


URL = "https://lrclib.net/api/search"


class Chunks(httpx.AsyncByteStream):
    """A body of ``count`` chunks, ``pause`` seconds apart, with no Content-Length; ``sent`` counts what was read."""

    def __init__(self, count: int, size: int = 1024, pause: float = 0.0) -> None:
        self.count, self.size, self.pause, self.sent = count, size, pause, 0

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for _ in range(self.count):
            await asyncio.sleep(self.pause)
            self.sent += 1
            yield b"x" * self.size


def client_streaming(stream: httpx.AsyncByteStream) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=stream)))


@pytest.mark.asyncio
async def test_a_body_over_the_cap_is_cut_off_without_reading_the_rest(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lookups, "MAX_BODY_BYTES", 10 * 1024)
    stream = Chunks(count=1000)
    with pytest.raises(OutboundBlocked):
        await safe_get(client_streaming(stream), URL)
    assert stream.sent < 20  # stopped near the cap, not after a megabyte


@pytest.mark.asyncio
async def test_a_declared_length_over_the_cap_is_refused_up_front(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lookups, "MAX_BODY_BYTES", 10)
    client, _ = client_for({URL: httpx.Response(200, content=b"x" * 11)})
    with pytest.raises(OutboundBlocked):
        await safe_get(client, URL)


@pytest.mark.asyncio
async def test_a_body_exactly_at_the_cap_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lookups, "MAX_BODY_BYTES", 10)
    client, _ = client_for({URL: httpx.Response(200, content=b"x" * 10)})
    assert len((await safe_get(client, URL)).content) == 10


@pytest.mark.asyncio
async def test_a_slow_body_is_cut_off_at_the_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lookups, "DEADLINE_SECONDS", 0.2)
    stream = Chunks(count=100, size=1, pause=0.1)
    with pytest.raises(OutboundBlocked):
        await safe_get(client_streaming(stream), URL)
    assert stream.sent < 10


@pytest.mark.asyncio
async def test_a_lookup_whose_answer_is_over_the_cap_finds_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    record = {"trackName": "Paper Lanterns", "artistName": "The Invented Band", "duration": 200, "plainLyrics": "la " * 500}
    client, _ = client_for({URL + "?track_name=Paper+Lanterns": httpx.Response(200, json=[record])})
    found = await find_lyrics(client, None, "Paper Lanterns", 200.0)
    assert found is not None  # within the cap it is found
    monkeypatch.setattr(lookups, "MAX_BODY_BYTES", 100)
    assert await find_lyrics(client, None, "Paper Lanterns", 200.0) is None


def test_the_default_user_agent_names_the_app_and_carries_no_personal_details(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ENRICH_USER_AGENT", raising=False)
    agent = lookups.user_agent()
    assert agent == "karaoke-game/0.1 (self-hosted karaoke app)"
    assert "@" not in agent
    assert "github" not in agent.lower()


@pytest.mark.asyncio
async def test_every_request_sends_that_user_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ENRICH_USER_AGENT", raising=False)
    seen: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["user-agent"])
        return httpx.Response(200, content=b"ok")

    await safe_get(httpx.AsyncClient(transport=httpx.MockTransport(handle)), URL)
    assert seen == ["karaoke-game/0.1 (self-hosted karaoke app)"]


def test_an_operator_can_still_set_their_own_user_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENRICH_USER_AGENT", "my-karaoke/2 (ops@example.test)")
    assert lookups.user_agent() == "my-karaoke/2 (ops@example.test)"


def test_the_music_routes_enricher_client_does_not_follow_redirects_by_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """safe_get follows (and checks) redirects per request; the client's own default must not."""
    monkeypatch.setattr(music_routes, "_enrichers", {})
    assert music_routes._enricher(MusicScanner(tmp_path)).client.follow_redirects is False  # noqa: SLF001

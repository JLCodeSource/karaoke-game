"""Online lookups for your music: LRCLIB lyrics, MusicBrainz recordings and Cover Art Archive covers (no network)."""

import json
import logging
from collections.abc import Callable
from urllib.parse import urlsplit

import httpx
import pytest

from lookups import (
    LookupFailedError,
    RateLimiter,
    find_cover,
    find_lyrics,
    find_lyrics_or_fail,
    find_release_or_fail,
    lucene_phrase,
    user_agent,
)
from shared.testing.logs import logged, text_of  # noqa: F401 - logged is a fixture, found by name

PNG = b"\x89PNG\r\n\x1a\nfake"


def transport(handler: Callable[[httpx.Request], httpx.Response]) -> tuple[httpx.AsyncClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    return httpx.AsyncClient(transport=httpx.MockTransport(record), follow_redirects=True), seen


def lrclib_record(
    duration: float, *, synced: bool = True, plain: bool = True, name: str = "Paper Lanterns"
) -> dict[str, object]:
    return {
        "trackName": name,
        "artistName": "The Invented Band",
        "duration": duration,
        "syncedLyrics": "[00:01.00]paper\n[00:02.00]lanterns" if synced else None,
        "plainLyrics": "paper\nlanterns" if plain else None,
    }


@pytest.mark.asyncio
async def test_lyrics_pick_the_closest_synced_record_and_judge_its_fit() -> None:
    client, seen = transport(
        lambda _: httpx.Response(200, json=[lrclib_record(230), lrclib_record(201.5), lrclib_record(185)])
    )
    found = await find_lyrics(client, "The Invented Band", "Paper Lanterns", 200.0)
    assert found is not None
    assert (found.kind, found.fit, found.duration) == ("synced", "synced", 201.5)
    assert found.text.startswith("[00:01.00]")
    params = dict(seen[0].url.params)
    assert (params["track_name"], params["artist_name"]) == ("Paper Lanterns", "The Invented Band")
    assert seen[0].headers["user-agent"] == user_agent()


@pytest.mark.asyncio
async def test_lyrics_a_few_seconds_further_off_are_approximate_and_far_off_is_nothing() -> None:
    client, _ = transport(lambda _: httpx.Response(200, json=[lrclib_record(215)]))
    found = await find_lyrics(client, "The Invented Band", "Paper Lanterns", 200.0)
    assert found is not None
    assert found.fit == "approx"
    client, _ = transport(lambda _: httpx.Response(200, json=[lrclib_record(260)]))
    assert await find_lyrics(client, "The Invented Band", "Paper Lanterns", 200.0) is None


@pytest.mark.asyncio
async def test_plain_lyrics_only_when_nothing_timed_fits() -> None:
    client, _ = transport(lambda _: httpx.Response(200, json=[lrclib_record(200, synced=False)]))
    found = await find_lyrics(client, "The Invented Band", "Paper Lanterns", 200.0)
    assert found is not None
    assert (found.kind, found.fit) == ("plain", "synced")


@pytest.mark.asyncio
async def test_lyrics_lookup_failures_are_just_nothing() -> None:
    client, _ = transport(lambda _: httpx.Response(500))
    assert await find_lyrics(client, "A", "B", 200.0) is None

    def broken(_: httpx.Request) -> httpx.Response:
        message = "no network"
        raise httpx.ConnectError(message)

    client, _ = transport(broken)
    assert await find_lyrics(client, "A", "B", 200.0) is None


def test_lucene_phrases_are_quoted_and_escaped() -> None:
    assert lucene_phrase('Say "Hi" (Live)') == '"Say \\"Hi\\" \\(Live\\)"'


def recording(score: int, length_ms: int | None, releases: list[tuple[str, str]]) -> dict[str, object]:
    return {
        "score": score,
        "length": length_ms,
        "releases": [{"id": rid, "title": title} for rid, title in releases],
    }


def musicbrainz_and_covers(
    recordings: list[dict[str, object]], covers: dict[str, bytes]
) -> Callable[[httpx.Request], httpx.Response]:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.host == "musicbrainz.org":
            return httpx.Response(200, json={"recordings": recordings})
        release = request.url.path.split("/")[2]
        if release in covers:
            return httpx.Response(200, content=covers[release], headers={"content-type": "image/png"})
        return httpx.Response(404)

    return handle


@pytest.mark.asyncio
async def test_cover_from_the_matching_release_with_the_album_preferred() -> None:
    recordings = [
        recording(100, 200_000, [("rel-single", "Paper Lanterns"), ("rel-album", "First Light")]),
        recording(60, 200_000, [("rel-weak", "Something Else")]),
    ]
    client, seen = transport(musicbrainz_and_covers(recordings, {"rel-album": PNG, "rel-single": b"other"}))
    found = await find_cover(client, RateLimiter(0), "The Invented Band", "Paper Lanterns", "First Light", 200.0)
    assert found is not None
    assert (found.data, found.mime, found.release_id) == (PNG, "image/png", "rel-album")
    query = dict(seen[0].url.params)["query"]
    assert query == 'recording:"Paper Lanterns" AND artist:"The Invented Band" AND release:"First Light"'
    assert seen[0].headers["user-agent"] == user_agent()


@pytest.mark.asyncio
async def test_cover_tries_the_next_release_and_skips_weak_or_wrong_length_matches() -> None:
    recordings = [
        recording(70, 200_000, [("rel-weak", "x")]),  # score too low
        recording(100, 400_000, [("rel-long", "x")]),  # a different recording length
        recording(95, 199_000, [("rel-none", "x"), ("rel-good", "y")]),
    ]
    client, _ = transport(musicbrainz_and_covers(recordings, {"rel-good": PNG, "rel-weak": PNG, "rel-long": PNG}))
    found = await find_cover(client, RateLimiter(0), "The Invented Band", "Paper Lanterns", None, 200.0)
    assert found is not None
    assert found.release_id == "rel-good"


@pytest.mark.asyncio
async def test_no_cover_without_an_artist_or_when_nothing_has_art() -> None:
    client, seen = transport(musicbrainz_and_covers([recording(100, None, [("rel", "x")])], {}))
    assert await find_cover(client, RateLimiter(0), None, "Paper Lanterns", None, 200.0) is None
    assert seen == [], "no lookup without an artist: too many songs share a title"
    assert await find_cover(client, RateLimiter(0), "The Invented Band", "Paper Lanterns", None, None) is None


@pytest.mark.asyncio
async def test_the_rate_limiter_spaces_calls() -> None:
    import time

    limiter = RateLimiter(0.05)
    start = time.monotonic()
    for _ in range(3):
        await limiter.wait()
    assert time.monotonic() - start >= 0.09


def test_user_agent_names_the_project_and_can_be_changed(monkeypatch: pytest.MonkeyPatch) -> None:
    assert user_agent().startswith("karaoke-game/")
    monkeypatch.setenv("ENRICH_USER_AGENT", "my-build/1.0 ( me@example.org )")
    assert user_agent() == "my-build/1.0 ( me@example.org )"


def test_json_fixture_shapes_round_trip() -> None:
    assert json.loads(json.dumps(lrclib_record(1)))["duration"] == 1


@pytest.fixture
def waits(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Retry-After waits do not sleep; each one asked for is listed."""
    asked: list[float] = []

    async def no_sleep(seconds: float) -> None:
        asked.append(seconds)

    monkeypatch.setattr("lookups.asyncio.sleep", no_sleep)
    return asked


@pytest.mark.asyncio
async def test_a_slow_down_answer_is_tried_once_more(waits: list[float]) -> None:
    import lookups

    answers = [httpx.Response(503, headers={"retry-after": "1"}), httpx.Response(200, json=[lrclib_record(200)])]
    client, seen = transport(lambda _: answers.pop(0))
    assert await find_lyrics(client, "A", "Paper Lanterns", 200.0) is not None
    assert (len(seen), waits) == (2, [1.0])
    client, seen = transport(lambda _: httpx.Response(429, headers={"retry-after": "120"}))
    assert await find_lyrics(client, "A", "B", 200.0) is None
    assert (len(seen), waits) == (1, [1.0]), "a wait longer than we are willing to make is not cut short: no retry"
    assert lookups.MAX_RETRY_WAIT < 120


@pytest.mark.asyncio
async def test_lookup_logs_name_the_host_and_error_class_never_the_title(
    logged: list[logging.LogRecord],  # noqa: F811 - the fixture, imported by name
) -> None:
    def broken(request: httpx.Request) -> httpx.Response:
        message = f"cannot reach {request.url}"
        raise httpx.ConnectError(message)

    client, _ = transport(broken)
    assert await find_lyrics(client, "Secret Artist", "Secret Title", 200.0) is None
    client, _ = transport(lambda _: httpx.Response(500))
    assert await find_lyrics(client, "Secret Artist", "Secret Title", 200.0) is None
    said = text_of(logged)
    assert any(urlsplit(f"//{word.strip(':,')}").hostname == "lrclib.net" for word in said.split()), said
    assert "ConnectError" in said
    assert "500" in said
    for hidden in ("Secret", "track_name", "https://", "?"):
        assert hidden not in said, f"the log says {hidden!r}"


def refused_with(status_code: int) -> Callable[[httpx.Request], httpx.Response]:
    return lambda _: httpx.Response(status_code)


def timing_out(request: httpx.Request) -> httpx.Response:
    message = "slow"
    raise httpx.ReadTimeout(message, request=request)


@pytest.mark.asyncio
@pytest.mark.parametrize("handler", [refused_with(404), lambda _: httpx.Response(200, json=[])], ids=["404", "empty"])
async def test_no_match_is_a_miss_not_a_failure(handler: Callable[[httpx.Request], httpx.Response]) -> None:
    client, _ = transport(handler)
    assert await find_lyrics_or_fail(client, "A", "B", 200.0) is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "handler",
    [timing_out, refused_with(500), refused_with(502), refused_with(429)],
    ids=["timeout", "500", "502", "429"],
)
async def test_a_failed_request_raises_instead_of_looking_like_a_miss(
    handler: Callable[[httpx.Request], httpx.Response],
    waits: list[float],  # noqa: ARG001 - keeps a 429's retry from sleeping
) -> None:
    client, _ = transport(handler)
    with pytest.raises(LookupFailedError):
        await find_lyrics_or_fail(client, "A", "B", 200.0)
    assert await find_lyrics(client, "A", "B", 200.0) is None, "find_lyrics keeps answering None for its other callers"


def releases_with_status(status: int) -> Callable[[httpx.Request], httpx.Response]:
    """MusicBrainz names one release for the recording; the Cover Art Archive answers its cover with ``status``."""

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.host == "musicbrainz.org":
            return httpx.Response(200, json={"recordings": [recording(100, 200000, [("rel-1", "First Light")])]})
        return httpx.Response(status)

    return handle


@pytest.mark.asyncio
async def test_a_release_gives_the_album_even_without_a_cover() -> None:
    client, _ = transport(releases_with_status(404))
    release = await find_release_or_fail(client, RateLimiter(0), "The Invented Band", "Paper Lanterns", None, 200.0)
    assert (release.album, release.art) == ("First Light", None)


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [429, 500])
async def test_a_failed_cover_request_is_not_a_miss(status: int) -> None:
    client, _ = transport(releases_with_status(status))
    with pytest.raises(LookupFailedError) as failed:
        await find_release_or_fail(client, RateLimiter(0), "The Invented Band", "Paper Lanterns", None, 200.0)
    assert failed.value.throttled


@pytest.mark.asyncio
async def test_a_server_that_asks_to_wait_is_marked_as_throttling() -> None:
    client, _ = transport(lambda _: httpx.Response(429, headers={"Retry-After": "120"}))
    with pytest.raises(LookupFailedError) as failed:
        await find_lyrics_or_fail(client, "The Invented Band", "Paper Lanterns", 200.0)
    assert failed.value.throttled

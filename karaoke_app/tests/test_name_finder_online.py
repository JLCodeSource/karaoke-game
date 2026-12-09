"""Candidates for a placeholder name from the audio's fingerprint: fpcalc, AcoustID and MusicBrainz (no network)."""

import logging
import stat
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

import name_finder
from lookups import LookupFailedError, RateLimiter
from name_finder import Fingerprint, Limiters, NameItem, find_fingerprint_candidates, find_name_candidates, fingerprint_file

FP = Fingerprint(215, "AQADtEyUaEmUKAmeA")
RECORDING = {
    "id": "rec-1",
    "title": "Blue Harbour",
    "length": 215000,
    "artist-credit": [
        {"name": "The Paper Lanterns", "joinphrase": " feat. "},
        {"name": "Marlow Quartet", "joinphrase": ""},
    ],
}


class CountingLimiter(RateLimiter):
    def __init__(self) -> None:
        super().__init__(0.0)
        self.waits = 0

    async def wait(self) -> None:
        self.waits += 1


def limiters() -> Limiters:
    return Limiters(CountingLimiter(), CountingLimiter())


def acoustid_answer(*results: dict[str, object]) -> httpx.Response:
    return httpx.Response(200, json={"status": "ok", "results": list(results)})


def fake_services(
    acoustid: Callable[[httpx.Request], httpx.Response], recordings: dict[str, dict[str, object]]
) -> tuple[httpx.AsyncClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "api.acoustid.org":
            return acoustid(request)
        assert request.url.host == "musicbrainz.org"
        found = recordings.get(request.url.path.rsplit("/", 1)[-1])
        return httpx.Response(200, json=found) if found else httpx.Response(404)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler)), seen


@pytest.mark.asyncio
async def test_acoustid_recordings_are_resolved_through_musicbrainz_and_ranked() -> None:
    client, seen = fake_services(
        lambda _: acoustid_answer(
            {"id": "a", "score": 0.95, "recordings": [{"id": "rec-1"}]},
            {"id": "b", "score": 0.7, "recordings": [{"id": "rec-2"}]},
            {"id": "c", "score": 0.2, "recordings": [{"id": "rec-3"}]},  # too unsure to offer
        ),
        {"rec-1": RECORDING, "rec-2": {**RECORDING, "id": "rec-2", "title": "Slow Tide", "length": 400000}},
    )
    found = await find_fingerprint_candidates(client, limiters(), "app-key", FP, 215.0)
    assert [(c.title, c.artist, c.source, c.recording_id) for c in found] == [
        ("Blue Harbour", "The Paper Lanterns feat. Marlow Quartet", "fingerprint", "rec-1"),
        ("Slow Tide", "The Paper Lanterns feat. Marlow Quartet", "fingerprint", "rec-2"),
    ]
    assert found[0].length == 215.0
    first = dict(seen[0].url.params)
    assert (first["client"], first["duration"], first["fingerprint"]) == ("app-key", "215", FP.fingerprint)
    assert "rec-3" not in " ".join(str(r.url) for r in seen)  # below the score floor: never resolved


@pytest.mark.asyncio
async def test_each_service_is_asked_at_its_own_rate() -> None:
    client, _ = fake_services(
        lambda _: acoustid_answer({"id": "a", "score": 0.9, "recordings": [{"id": "rec-1"}, {"id": "rec-2"}]}),
        {"rec-1": RECORDING, "rec-2": RECORDING},
    )
    both = limiters()
    await find_fingerprint_candidates(client, both, "k", FP, None)
    assert isinstance(both.acoustid, CountingLimiter)
    assert isinstance(both.musicbrainz, CountingLimiter)
    assert (both.acoustid.waits, both.musicbrainz.waits) == (1, 2)


@pytest.mark.asyncio
async def test_a_recording_musicbrainz_does_not_know_is_skipped_but_a_failed_request_is_a_failure() -> None:
    client, _ = fake_services(
        lambda _: acoustid_answer({"id": "a", "score": 0.9, "recordings": [{"id": "gone"}, {"id": "rec-1"}]}),
        {"rec-1": RECORDING},
    )
    assert [c.recording_id for c in await find_fingerprint_candidates(client, limiters(), "k", FP, None)] == ["rec-1"]

    broken = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(500)))
    with pytest.raises(LookupFailedError):
        await find_fingerprint_candidates(broken, limiters(), "k", FP, None)


@pytest.mark.asyncio
async def test_an_acoustid_answer_with_no_results_is_no_candidates() -> None:
    client, _ = fake_services(lambda _: acoustid_answer(), {})
    assert await find_fingerprint_candidates(client, limiters(), "k", FP, None) == []


@pytest.mark.asyncio
async def test_a_musicbrainz_failure_is_a_failure_and_the_logs_hold_no_names(caplog: pytest.LogCaptureFixture) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.acoustid.org":
            return acoustid_answer({"id": "a", "score": 0.9, "recordings": [{"id": "rec-1"}]})
        return httpx.Response(503, headers={"retry-after": "0"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    caplog.set_level(logging.DEBUG)
    with pytest.raises(LookupFailedError):
        await find_fingerprint_candidates(client, limiters(), "app-key", FP, None)
    assert "app-key" not in caplog.text
    assert FP.fingerprint not in caplog.text


def script(tmp_path: Path, body: str) -> str:
    path = tmp_path / "fake-fpcalc"
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


@pytest.mark.asyncio
async def test_fpcalc_output_is_read(tmp_path: Path) -> None:
    binary = script(tmp_path, 'echo \'{"duration": 215.3, "fingerprint": "AQADtEyUaEmUKAmeA"}\'')
    assert await fingerprint_file(tmp_path / "song.mp3", binary) == Fingerprint(215, "AQADtEyUaEmUKAmeA")


@pytest.mark.asyncio
async def test_a_missing_or_failing_fpcalc_gives_no_fingerprint(tmp_path: Path) -> None:
    assert await fingerprint_file(tmp_path / "song.mp3", str(tmp_path / "not-installed")) is None
    assert await fingerprint_file(tmp_path / "song.mp3", script(tmp_path, "exit 3")) is None
    assert await fingerprint_file(tmp_path / "song.mp3", script(tmp_path, "echo not json")) is None


@pytest.mark.asyncio
async def test_without_a_key_only_the_folder_context_is_used(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("ACOUSTID_KEY", raising=False)

    def forbidden(_: httpx.Request) -> httpx.Response:
        pytest.fail("no request may be made without a key")

    client = httpx.AsyncClient(transport=httpx.MockTransport(forbidden))
    item = NameItem("Glass Tower.mp3", "Glass Tower", None, None, 200.0, "Marlow Quartet - Night Shift")
    found = await find_name_candidates(item, tmp_path / "x.mp3", client)
    assert [(c.title, c.artist) for c in found] == [("Glass Tower", "Marlow Quartet")]


@pytest.mark.asyncio
async def test_fpcalc_output_of_the_wrong_shape_gives_no_fingerprint(tmp_path: Path) -> None:
    for out in ["[1, 2]", '{"duration": "long", "fingerprint": "AQ"}', '{"duration": 5}']:
        assert await fingerprint_file(tmp_path / "s.mp3", script(tmp_path, f"echo '{out}'")) is None


@pytest.mark.asyncio
async def test_a_recording_id_that_is_not_an_id_is_never_requested() -> None:
    client, seen = fake_services(
        lambda _: acoustid_answer({"id": "a", "score": 0.9, "recordings": [{"id": "../../evil"}, {"id": 7}]}), {}
    )
    assert await find_fingerprint_candidates(client, limiters(), "k", FP, None) == []
    assert [r.url.host for r in seen] == ["api.acoustid.org"]


@pytest.mark.asyncio
async def test_a_file_that_cannot_be_fingerprinted_gets_the_folder_context_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    async def nothing(_path: Path, _binary: str = "fpcalc") -> None:
        return None

    monkeypatch.setenv("ACOUSTID_KEY", "app-key")
    monkeypatch.setattr(name_finder, "fingerprint_file", nothing)
    item = NameItem("Glass Tower.mp3", "Glass Tower", None, None, 200.0, "Marlow Quartet - Night Shift")
    found = await find_name_candidates(item, tmp_path / "x.mp3", httpx.AsyncClient())
    assert [(c.title, c.artist) for c in found] == [("Glass Tower", "Marlow Quartet")]

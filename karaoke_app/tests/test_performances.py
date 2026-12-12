"""Scores on the server: record, the song's board, a player's history (real Postgres; skipped without it)."""

import asyncio
import importlib
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import httpx2
import pytest
from conftest import HOST_SESSION
from fastapi.testclient import TestClient
from sqlalchemy import text
from turns import as_player, queue_turn

from catalog import Catalog, SongDoc
from db import make_engine, make_sessions


@pytest.fixture
def song_ids(database_url: str) -> list[str]:
    ids = [str(uuid.uuid4()), str(uuid.uuid4())]

    async def seed() -> None:
        engine = make_engine(database_url)
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE songs, players CASCADE"))
        catalog = Catalog(make_sessions(engine))
        for song_id, title in zip(ids, ("Paper Lanterns", "Quiet Orbit"), strict=True):
            await catalog.add(song_id, SongDoc(title=title, artist="The Invented Band"), status="completed")
        await engine.dispose()

    asyncio.run(seed())
    return ids


@pytest.fixture
def api(database_url: str, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> Iterator[TestClient]:
    request.getfixturevalue("song_ids")  # the songs must exist before scores can refer to them
    monkeypatch.setenv("DATABASE_URL", database_url)
    with TestClient(importlib.import_module("main").app, base_url="http://game.test") as client:
        yield client


def test_results_rank_on_the_board_and_personal_bests(api: TestClient, song_ids: list[str]) -> None:
    lanterns = song_ids[0]
    as_player(api, "Ann")
    first = api.post("/api/v1/performances", json={"song_id": lanterns, "score": 70, "details": {"counts": {"perfect": 3}}})
    assert first.status_code == 201
    assert (first.json()["rank"], first.json()["personal_best"]) == (1, True)
    assert api.post("/api/v1/performances", json={"song_id": lanterns, "score": 60}).json()["personal_best"] is False
    as_player(api, "Bob")
    bob = api.post("/api/v1/performances", json={"song_id": lanterns, "score": 85}).json()
    assert (bob["rank"], bob["personal_best"]) == (1, True)
    as_player(api, "Cat")
    assert api.post("/api/v1/performances", json={"song_id": lanterns, "score": 75}).json()["rank"] == 2

    board = api.get(f"/api/v1/songs/{lanterns}/leaderboard").json()["entries"]
    assert [(e["name"], e["score"]) for e in board] == [("Bob", 85), ("Cat", 75), ("Ann", 70)], "each player's best once"
    assert api.get(f"/api/v1/songs/{song_ids[1]}/leaderboard").json() == {"entries": []}


def test_my_history_newest_first(api: TestClient, song_ids: list[str]) -> None:
    as_player(api, "Ann")
    api.post("/api/v1/performances", json={"song_id": song_ids[0], "score": 50})
    api.post("/api/v1/performances", json={"song_id": song_ids[1], "score": 90, "details": {"key": -2}})
    mine = api.get("/api/v1/me/performances").json()["performances"]
    assert [(p["title"], p["score"]) for p in mine] == [("Quiet Orbit", 90), ("Paper Lanterns", 50)]
    assert mine[0]["details"] == {"key": -2}
    as_player(api, "Bob")
    assert api.get("/api/v1/me/performances").json() == {"performances": []}, "only your own"


def test_refusals(api: TestClient, song_ids: list[str]) -> None:
    assert api.post("/api/v1/performances", json={"song_id": song_ids[0], "score": 50}).status_code == 401
    as_player(api, "Ann")
    assert api.post("/api/v1/performances", json={"song_id": song_ids[0], "score": 101}).status_code == 422
    assert api.post("/api/v1/performances", json={"song_id": str(uuid.uuid4()), "score": 50}).status_code == 404
    assert api.get("/api/v1/songs/not-a-song/leaderboard").status_code == 404
    other_site = api.post(
        "/api/v1/performances", json={"song_id": song_ids[0], "score": 50}, headers={"Origin": "https://evil.example"}
    )
    assert other_site.status_code == 403


def guest_result(api: TestClient, song_id: str, score: int, name: str = "Dee", claim: str | None = None) -> dict[str, str]:
    body: dict[str, object] = {"song_id": song_id, "name": name, "score": score}
    if claim:
        body["claim_token"] = claim
    response = api.post("/api/v1/guest-performances", json=body)
    assert response.status_code == 201, response.text
    result: dict[str, str] = response.json()
    return result


def test_guest_scores_are_claimed_by_a_player_later(api: TestClient, song_ids: list[str]) -> None:
    api.cookies.clear()
    first = guest_result(api, song_ids[0], 64)
    token = first["claim_token"]
    second = guest_result(api, song_ids[1], 90, claim=token)
    assert second["claim_token"] == token, "the same guest keeps one token"
    assert api.get(f"/api/v1/songs/{song_ids[0]}/leaderboard").json() == {"entries": []}, "unclaimed scores stay off boards"

    as_player(api, "Dee")
    assert api.get("/api/v1/me/performances").json() == {"performances": []}
    claimed = api.post("/api/v1/me/claim", json={"claim_token": token})
    assert claimed.status_code == 200
    assert claimed.json() == {"claimed": 2}
    mine = api.get("/api/v1/me/performances").json()["performances"]
    assert sorted(p["score"] for p in mine) == [64, 90]
    board = api.get(f"/api/v1/songs/{song_ids[0]}/leaderboard").json()["entries"]
    assert [(e["name"], e["score"]) for e in board] == [("Dee", 64)]

    again = api.post("/api/v1/me/claim", json={"claim_token": token})
    assert again.json() == {"claimed": 0}, "a token works once"
    as_player(api, "Eve")
    assert api.post("/api/v1/me/claim", json={"claim_token": token}).json() == {"claimed": 0}
    assert api.get("/api/v1/me/performances").json() == {"performances": []}


def test_guest_and_claim_refusals(api: TestClient, song_ids: list[str]) -> None:
    api.cookies.clear()
    assert api.post("/api/v1/guest-performances", json={"song_id": song_ids[0], "name": " ", "score": 5}).status_code == 422
    too_high = {"song_id": song_ids[0], "name": "Dee", "score": 101}
    assert api.post("/api/v1/guest-performances", json=too_high).status_code == 422
    unknown = {"song_id": str(uuid.uuid4()), "name": "Dee", "score": 5}
    assert api.post("/api/v1/guest-performances", json=unknown).status_code == 404
    assert api.post("/api/v1/me/claim", json={"claim_token": "x" * 20}).status_code == 401
    as_player(api, "Dee")
    assert api.post("/api/v1/me/claim", json={"claim_token": "short"}).status_code == 422
    cross = api.post("/api/v1/me/claim", json={"claim_token": "x" * 20}, headers={"Origin": "https://evil.example"})
    assert cross.status_code == 403


def run_sql(database_url: str, sql: str, **params: str) -> None:
    """One statement on the test database, behind the app's back (to backdate rows, say)."""

    async def go() -> None:
        engine = make_engine(database_url)
        async with engine.begin() as conn:
            await conn.execute(text(sql), params)
        await engine.dispose()

    asyncio.run(go())


def night_board(api: TestClient, since: datetime) -> list[dict[str, object]]:
    response = api.get("/api/v1/scoreboard/night", params={"since": since.isoformat()})
    assert response.status_code == 200, response.text
    entries: list[dict[str, object]] = response.json()["entries"]
    return entries


def played(perfects: int, best_combo: int) -> dict[str, object]:
    """The details the player saves: the judgement tally and the combo."""
    return {"judgements": {"perfect": perfects, "great": 0, "good": 0, "miss": 0}, "combo": {"best": best_combo, "score": 0}}


def test_the_nights_board_ranks_each_singer_since_the_night_began(api: TestClient, song_ids: list[str]) -> None:
    lanterns, orbit = song_ids
    as_player(api, "Ann")
    api.post("/api/v1/performances", json={"song_id": lanterns, "score": 99, "details": played(40, 40)})  # last night
    since = datetime.now(UTC)
    api.post("/api/v1/performances", json={"song_id": lanterns, "score": 70, "details": played(5, 8)})
    api.post("/api/v1/performances", json={"song_id": orbit, "score": 60, "details": played(2, 15)})
    as_player(api, "Bob")
    api.post("/api/v1/performances", json={"song_id": orbit, "score": 85, "details": played(9, 10)})
    api.cookies.clear()
    token = guest_result(api, lanterns, 90)["claim_token"]
    guest_result(api, orbit, 50, claim=token)  # no details: nothing to count but the score

    assert night_board(api, since) == [
        {"name": "Dee", "total": 140, "songs": 2, "best_combo": 0, "perfects": 0},
        {"name": "Ann", "total": 130, "songs": 2, "best_combo": 15, "perfects": 7},
        {"name": "Bob", "total": 85, "songs": 1, "best_combo": 10, "perfects": 9},
    ]


def test_a_night_reaches_back_a_day_at_most(api: TestClient, song_ids: list[str], database_url: str) -> None:
    api.cookies.clear()
    guest_result(api, song_ids[0], 80, name="Old")
    guest_result(api, song_ids[0], 40, name="New")

    run_sql(database_url, "UPDATE performances SET created_at = now() - interval '2 days' WHERE guest_name = 'Old'")
    week_ago = datetime.now(UTC) - timedelta(days=7)
    assert [entry["name"] for entry in night_board(api, week_ago)] == ["New"], "an open board never lists older scores"


def turn_result(
    api: TestClient, entry_id: str, score: int, details: dict[str, object] | None = None, *, host_on_tv: bool = True
) -> httpx2.Response:
    """The TV saves the turn it played, with a host signed in on it unless ``host_on_tv`` is False."""
    return api.post(
        f"/api/v1/queue/{entry_id}/result",
        json={"score": score, "details": details or {}},
        headers=HOST_SESSION if host_on_tv else {},
    )


def test_the_tv_saves_a_turns_result_under_its_singers(api: TestClient, song_ids: list[str]) -> None:
    lanterns = song_ids[0]
    since = datetime.now(UTC)
    as_player(api, "Ann")
    entry = queue_turn(api, lanterns, ["Ann", "Cal"])  # Ann joins the turn signed in; Cal has no account
    api.post("/api/v1/queue/next")
    api.cookies.clear()  # the TV has a host signed in, and no player

    saved = turn_result(api, entry, 80, played(6, 12))

    assert saved.status_code == 201, saved.text
    assert saved.json() == {"saved": [{"name": "Ann", "player": True}, {"name": "Cal", "player": False}]}
    board = api.get(f"/api/v1/songs/{lanterns}/leaderboard").json()["entries"]
    assert [(e["name"], e["score"]) for e in board] == [("Ann", 80)], "Ann's account has it; Cal's is a guest's"
    night = [(e["name"], e["total"], e["perfects"]) for e in night_board(api, since)]
    assert night == [("Ann", 80, 6), ("Cal", 80, 6)], "each singer of the turn is on the night's board"


def sung_turn(api: TestClient, song_id: str, singers: list[str]) -> str:
    """A turn queued by nobody signed in, now being sung."""
    api.cookies.clear()
    entry = queue_turn(api, song_id, singers)
    api.post("/api/v1/queue/next")
    return entry


def test_each_singer_of_a_duet_gets_their_own_score(api: TestClient, song_ids: list[str]) -> None:
    since = datetime.now(UTC)
    entry = sung_turn(api, song_ids[0], ["Ann", "Cal"])
    body = {"score": 77, "details": played(6, 12), "second": {"name": "cal", "score": 35, "details": played(1, 12)}}

    saved = api.post(f"/api/v1/queue/{entry}/result", json=body, headers=HOST_SESSION)

    assert saved.status_code == 201, saved.text
    night = [(e["name"], e["total"], e["perfects"]) for e in night_board(api, since)]
    assert night == [("Ann", 77, 6), ("Cal", 35, 1)]


def test_a_second_singers_score_is_held_to_the_same_limits(api: TestClient, song_ids: list[str]) -> None:
    entry = sung_turn(api, song_ids[0], ["Ann", "Cal"])
    for second in ({"name": "Cal", "score": 101}, {"name": "Cal", "score": 5, "details": {"x": "y" * 100_000}}):
        refused = api.post(f"/api/v1/queue/{entry}/result", json={"score": 50, "second": second})
        assert refused.status_code == 422, refused.text


def test_with_no_host_on_the_tv_a_turns_result_goes_on_no_account(api: TestClient, song_ids: list[str]) -> None:
    lanterns = song_ids[0]
    since = datetime.now(UTC)
    as_player(api, "Ann")
    entry = queue_turn(api, lanterns, ["Ann", "Cal"])
    api.post("/api/v1/queue/next")
    api.cookies.clear()  # anyone on the party's network could send this: it must not reach Ann's account

    saved = turn_result(api, entry, 80, played(6, 12), host_on_tv=False)

    assert saved.status_code == 201, saved.text
    assert saved.json() == {"saved": [{"name": "Ann", "player": False}, {"name": "Cal", "player": False}]}
    assert api.get(f"/api/v1/songs/{lanterns}/leaderboard").json()["entries"] == [], "no account has it"
    night = [(e["name"], e["total"]) for e in night_board(api, since)]
    assert night == [("Ann", 80), ("Cal", 80)], "the night's board still counts both, as guests"
    assert turn_result(api, entry, 99).status_code == 409, "saved once: a host's TV coming second can't change it"


def test_only_the_player_who_joined_a_turn_signed_in_gets_it_on_their_account(api: TestClient, song_ids: list[str]) -> None:
    lanterns = song_ids[0]
    as_player(api, "Ann")
    as_player(api, "Bob")
    shared = queue_turn(api, lanterns, ["Ann", "Bob"])  # Bob, signed in, names Ann too: that doesn't make it Ann's
    api.cookies.clear()
    anyones = queue_turn(api, lanterns, ["Bob"])  # nobody signed in queued this one, though it names Bob
    api.post("/api/v1/queue/next")
    assert turn_result(api, shared, 70).json() == {
        "saved": [{"name": "Ann", "player": False}, {"name": "Bob", "player": True}]
    }
    api.post("/api/v1/queue/next")
    assert turn_result(api, anyones, 95).json() == {"saved": [{"name": "Bob", "player": False}]}
    board = api.get(f"/api/v1/songs/{lanterns}/leaderboard").json()["entries"]
    assert [(e["name"], e["score"]) for e in board] == [("Bob", 70)]


def test_a_turns_result_is_saved_once_after_it_is_sung_and_within_a_day(
    api: TestClient, song_ids: list[str], database_url: str
) -> None:
    lanterns = song_ids[0]
    api.cookies.clear()
    turn = queue_turn(api, lanterns, ["Dee"])
    assert turn_result(api, turn, 50).status_code == 409, "not before it is sung"
    api.post("/api/v1/queue/next")
    assert turn_result(api, turn, 101).status_code == 422
    other_site = api.post(f"/api/v1/queue/{turn}/result", json={"score": 50}, headers={"Origin": "https://evil.example"})
    assert other_site.status_code == 403
    assert turn_result(api, turn, 50).status_code == 201
    assert turn_result(api, turn, 99).status_code == 409, "once"
    assert turn_result(api, str(uuid.uuid4()), 50).status_code == 404
    assert turn_result(api, "not-a-turn", 50).status_code == 404

    open_turn = queue_turn(api, lanterns, [])
    api.post("/api/v1/queue/next")
    assert turn_result(api, open_turn, 60).json() == {"saved": []}, "nobody named: nobody to save it for"

    old = queue_turn(api, lanterns, ["Eve"])
    api.post("/api/v1/queue/next")
    run_sql(database_url, "UPDATE queue_entries SET created_at = now() - interval '2 days' WHERE entry_id = :id", id=old)
    assert turn_result(api, old, 60).status_code == 409, "an old turn's result can't be saved now"

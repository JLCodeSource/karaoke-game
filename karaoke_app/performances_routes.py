"""HTTP API for scores kept on the server.

* ``POST /api/v1/performances``           ``{song_id, score, details}``: the signed-in player's result (201), with its
  rank on the song's board and whether it is their best there
* ``POST /api/v1/guest-performances``     ``{name, song_id, score, details, claim_token?}``: a guest's result (201) with a
  ``claim_token`` for the guest's browser to keep; it is not on any board until a player claims it
* ``POST /api/v1/me/claim``               ``{claim_token}``: the signed-in player takes the guest's scores (``claimed`` count)
* ``GET  /api/v1/songs/{id}/leaderboard``  each player's best on the song
* ``GET  /api/v1/scoreboard/night``       ``?since=``: each singer's total, songs, best combo and Perfects since then
* ``GET  /api/v1/me/performances``         the signed-in player's latest results
* ``DELETE /api/v1/me/performances/{id}``  delete one of their own results (204; 404 for anyone else's)
* ``DELETE /api/v1/me/performances``       delete all of their results (``{"deleted": n}``)
"""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import AwareDatetime, BaseModel, Field

from auth import host_if_any
from error_handlers import refusal
from host_audit import Actor
from performances import NightEntry, Performances, SavedSinger, TurnNotOpenError, UnknownSongError, UnknownTurnError
from players_routes import PlayerDep, same_origin
from rate_limit import same_origin_and_limited
from shared.schemas.song_package import SONG_ID_PATTERN

router = APIRouter()
guest_score_guards = same_origin_and_limited("guest-scores", lambda settings: settings.rate_limit_guest_scores)


class TurnResult(BaseModel):
    score: int = Field(ge=0, le=100)
    details: dict[str, Any] = Field(default_factory=dict)


class SecondResult(TurnResult):
    """What a duet's second singer scored on their own phone."""

    name: str = Field(min_length=1, max_length=100)


class TurnResults(TurnResult):
    second: SecondResult | None = None


class Result(TurnResult):
    song_id: str = Field(pattern=SONG_ID_PATTERN)


class GuestResult(Result):
    name: str = Field(min_length=1, max_length=100)
    claim_token: str | None = Field(default=None, max_length=100)


class Claim(BaseModel):
    claim_token: str = Field(min_length=20, max_length=100)


LONGEST_NIGHT = timedelta(days=1)  # the night's board is open and names guests: it never reaches further back
MAX_DETAILS = 20_000  # characters of a result's details, as Python prints them


def refuse_large_details(body: TurnResult) -> None:
    if len(str(body.details)) > MAX_DETAILS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "details too large")


def get_performances(request: Request) -> Performances:
    performances: Performances | None = getattr(request.app.state, "performances", None)
    if performances is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Scores on the server need the catalog database")
    return performances


PerformancesDep = Annotated[Performances, Depends(get_performances)]


@router.post("/api/v1/performances", status_code=status.HTTP_201_CREATED, dependencies=[Depends(same_origin)])
async def record_performance(body: Result, player: PlayerDep, performances: PerformancesDep) -> dict[str, Any]:
    refuse_large_details(body)
    try:
        recorded = await performances.record(player.player_id, body.song_id, body.score, body.details)
    except UnknownSongError as err:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Song not found") from err
    return {"performance_id": recorded.performance_id, "rank": recorded.rank, "personal_best": recorded.personal_best}


@router.post("/api/v1/guest-performances", status_code=status.HTTP_201_CREATED, dependencies=guest_score_guards)
async def record_guest_performance(body: GuestResult, performances: PerformancesDep) -> dict[str, Any]:
    refuse_large_details(body)
    try:
        performance_id, token = await performances.record_guest(
            body.name, body.song_id, body.score, body.details, body.claim_token
        )
    except UnknownSongError as err:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Song not found") from err
    except ValueError as err:
        raise refusal(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "A name is needed", err, f"guest score for {body.song_id}"
        ) from err
    return {"performance_id": performance_id, "claim_token": token}


@router.post("/api/v1/queue/{entry_id}/result", status_code=status.HTTP_201_CREATED, dependencies=guest_score_guards)
async def record_turn_result(
    entry_id: str, body: TurnResults, performances: PerformancesDep, host: Annotated[Actor | None, Depends(host_if_any)]
) -> dict[str, list[SavedSinger]]:
    """Open to the party's network; only with a host signed in on the TV does a player's turn reach their account."""
    refuse_large_details(body)
    own: dict[str, tuple[int, dict[str, Any]]] = {}
    if body.second:
        refuse_large_details(body.second)
        own[body.second.name] = (body.second.score, body.second.details)
    try:
        return {
            "saved": await performances.record_turn(entry_id, body.score, body.details, own=own, on_accounts=host is not None)
        }
    except UnknownTurnError as err:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such turn") from err
    except TurnNotOpenError as err:
        raise refusal(status.HTTP_409_CONFLICT, "This turn has no result to save", err, f"result of turn {entry_id}") from err


@router.post("/api/v1/me/claim", dependencies=[Depends(same_origin)])
async def claim_scores(body: Claim, player: PlayerDep, performances: PerformancesDep) -> dict[str, int]:
    return {"claimed": await performances.claim(player.player_id, body.claim_token)}


@router.get("/api/v1/songs/{song_id}/leaderboard")
async def leaderboard(
    song_id: str, performances: PerformancesDep, limit: Annotated[int, Query(ge=1, le=100)] = 10
) -> dict[str, Any]:
    try:
        return {"entries": await performances.board(song_id, limit)}
    except ValueError as err:  # not a UUID
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Song not found") from err


@router.get("/api/v1/scoreboard/night")
async def night_board(
    since: AwareDatetime, performances: PerformancesDep, limit: Annotated[int, Query(ge=1, le=50)] = 20
) -> dict[str, list[NightEntry]]:
    return {"entries": await performances.night(max(since, datetime.now(UTC) - LONGEST_NIGHT), limit)}


@router.get("/api/v1/me/performances")
async def my_performances(player: PlayerDep, performances: PerformancesDep) -> dict[str, Any]:
    return {"performances": await performances.history(player.player_id)}


@router.delete(
    "/api/v1/me/performances/{performance_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(same_origin)]
)
async def delete_my_performance(performance_id: str, player: PlayerDep, performances: PerformancesDep) -> Response:
    if not await performances.delete_one(player.player_id, performance_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Performance not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/api/v1/me/performances", dependencies=[Depends(same_origin)])
async def delete_my_performances(player: PlayerDep, performances: PerformancesDep) -> dict[str, int]:
    return {"deleted": await performances.delete_all(player.player_id)}

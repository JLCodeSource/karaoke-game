"""HTTP API for scores kept on the server.

* ``POST /api/v1/performances``           ``{song_id, score, details}``: the signed-in player's result (201), with its
  rank on the song's board and whether it is their best there
* ``GET  /api/v1/songs/{id}/leaderboard``  each player's best on the song
* ``GET  /api/v1/me/performances``         the signed-in player's latest results
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from performances import Performances, UnknownSongError
from players_routes import PlayerDep, same_origin
from shared.schemas.song_package import SONG_ID_PATTERN

router = APIRouter()


class Result(BaseModel):
    song_id: str = Field(pattern=SONG_ID_PATTERN)
    score: int = Field(ge=0, le=100)
    details: dict[str, Any] = Field(default_factory=dict)


def get_performances(request: Request) -> Performances:
    performances: Performances | None = getattr(request.app.state, "performances", None)
    if performances is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Scores on the server need the catalog database")
    return performances


PerformancesDep = Annotated[Performances, Depends(get_performances)]


@router.post("/api/v1/performances", status_code=status.HTTP_201_CREATED, dependencies=[Depends(same_origin)])
async def record_performance(body: Result, player: PlayerDep, performances: PerformancesDep) -> dict[str, Any]:
    if len(str(body.details)) > 20_000:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "details too large")
    try:
        recorded = await performances.record(player.player_id, body.song_id, body.score, body.details)
    except UnknownSongError as err:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Song not found") from err
    return {"performance_id": recorded.performance_id, "rank": recorded.rank, "personal_best": recorded.personal_best}


@router.get("/api/v1/songs/{song_id}/leaderboard")
async def leaderboard(
    song_id: str, performances: PerformancesDep, limit: Annotated[int, Query(ge=1, le=100)] = 10
) -> dict[str, Any]:
    try:
        return {"entries": await performances.board(song_id, limit)}
    except ValueError as err:  # not a UUID
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Song not found") from err


@router.get("/api/v1/me/performances")
async def my_performances(player: PlayerDep, performances: PerformancesDep) -> dict[str, Any]:
    return {"performances": await performances.history(player.player_id)}

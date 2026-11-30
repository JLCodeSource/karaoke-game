"""HTTP API for quality ratings of separated stems (see ratings.py). A signed-in player rates, from this site.

* ``POST /api/v1/ratings``   one judgement (201, with its ``rating_id``)
* ``GET  /api/v1/ratings``   ``{ratings}`` newest first; ``song_id``, ``option``, ``stem`` and ``limit`` narrow them
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from players_routes import PlayerDep, same_origin
from ratings import MAX_PAGE, NewRating, RatingOut, Ratings, Stem
from shared.schemas.song_package import SONG_ID_PATTERN

router = APIRouter()


def get_ratings(request: Request) -> Ratings:
    ratings: Ratings | None = getattr(request.app.state, "ratings", None)
    if ratings is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Ratings need the catalog database")
    return ratings


RatingsDep = Annotated[Ratings, Depends(get_ratings)]


@router.post("/api/v1/ratings", status_code=status.HTTP_201_CREATED, dependencies=[Depends(same_origin)])
async def add_rating(body: NewRating, _player: PlayerDep, ratings: RatingsDep) -> dict[str, str]:
    return {"rating_id": await ratings.add(body)}


@router.get("/api/v1/ratings")
async def list_ratings(
    _player: PlayerDep,
    ratings: RatingsDep,
    song_id: Annotated[str | None, Query(pattern=SONG_ID_PATTERN)] = None,
    option: str | None = None,
    stem: Stem | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = MAX_PAGE,
) -> dict[str, list[RatingOut]]:
    return {"ratings": await ratings.list(song_id=song_id, option=option, stem=stem, limit=limit)}

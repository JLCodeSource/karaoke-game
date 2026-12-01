"""HTTP API for pitch debug traces (see pitch_traces.py).

* ``POST /api/v1/debug/pitch-traces``       a signed-in player uploads a trace as a JSON body (same origin, size capped; 201)
* ``GET  /api/v1/debug/pitch-traces``       the coordinator lists them, newest first (``X-API-Key``)
* ``GET  /api/v1/debug/pitch-traces/{id}``  the coordinator fetches one trace's JSON (``X-API-Key``)
* ``DELETE /api/v1/debug/pitch-traces/{id}``  the coordinator deletes one (``X-API-Key``; 204)
* ``GET    /api/v1/me/pitch-traces``         the signed-in player's own traces, newest first
* ``GET    /api/v1/me/pitch-traces/{id}``    one of their traces (404 for anyone else's)
* ``DELETE /api/v1/me/pitch-traces/{id}``    delete one of theirs (204; 404 for anyone else's)
* ``DELETE /api/v1/me/pitch-traces``         delete all of theirs (``{"deleted": n}``)
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import ValidationError

from auth import require_api_key
from deps import get_pitch_traces
from pitch_traces import PitchTrace, PitchTraceStore, TraceInfo
from players_routes import PlayerDep, same_origin
from settings import get_settings

router = APIRouter()
StoreDep = Annotated[PitchTraceStore, Depends(get_pitch_traces)]
BASE = "/api/v1/debug/pitch-traces"


@router.post(BASE, status_code=status.HTTP_201_CREATED, dependencies=[Depends(same_origin)])
async def upload(request: Request, store: StoreDep, player: PlayerDep) -> TraceInfo:
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Send application/json")
    limit = get_settings().pitch_trace_max_bytes
    parts: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "That pitch trace is too large")
        parts.append(chunk)
    body = b"".join(parts)
    try:
        trace = PitchTrace.model_validate_json(body)
    except ValidationError as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Not a pitch trace") from err
    return await store.save(body, trace, str(player.player_id))


@router.get(BASE, dependencies=[Depends(require_api_key)])
async def list_traces(store: StoreDep) -> dict[str, list[TraceInfo]]:
    return {"traces": await store.list()}


@router.get(BASE + "/{trace_id}", dependencies=[Depends(require_api_key)])
async def fetch(trace_id: str, store: StoreDep) -> Response:
    body = await store.get(trace_id)
    if body is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Pitch trace not found")
    return Response(body, media_type="application/json")


@router.delete(BASE + "/{trace_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_api_key)])
async def remove(trace_id: str, store: StoreDep) -> Response:
    if not await store.delete(trace_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Pitch trace not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


ME = "/api/v1/me/pitch-traces"


@router.get(ME)
async def my_traces(store: StoreDep, player: PlayerDep) -> dict[str, list[TraceInfo]]:
    return {"traces": await store.list_for(str(player.player_id))}


@router.get(ME + "/{trace_id}")
async def my_trace(trace_id: str, store: StoreDep, player: PlayerDep) -> Response:
    body = await store.get_for(str(player.player_id), trace_id)
    if body is None:  # someone else's trace is 404 too: its existence is not revealed
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Pitch trace not found")
    return Response(body, media_type="application/json")


@router.delete(ME + "/{trace_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(same_origin)])
async def remove_mine(trace_id: str, store: StoreDep, player: PlayerDep) -> Response:
    if not await store.delete_for(str(player.player_id), trace_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Pitch trace not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(ME, dependencies=[Depends(same_origin)])
async def remove_all_mine(store: StoreDep, player: PlayerDep) -> dict[str, int]:
    return {"deleted": await store.delete_all_for(str(player.player_id))}

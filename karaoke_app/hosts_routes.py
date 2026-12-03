"""HTTP API for the host role (docs/security/hosts.md). Every route needs a host's session or the API key.

* ``GET    /api/v1/hosts``              every host: ``{"hosts": [{player_id, name}]}``
* ``POST   /api/v1/hosts`` ``{name}``   make that player a host (201); 404 for an unknown name, 409 when they have no
  authenticator app or passkey yet. The API key is how the first host is made over HTTP (or ``python -m host_cli``).
* ``DELETE /api/v1/hosts/{player_id}``  end their host role (204); 404 when they are not a host
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field

from auth import require_host
from players import SecondFactorNeededError, UnknownPlayerError
from players_routes import AccountsDep, Me

router = APIRouter(dependencies=[Depends(require_host)])


class HostName(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class Hosts(BaseModel):
    hosts: list[Me]


@router.get("/api/v1/hosts")
async def list_hosts(accounts: AccountsDep) -> Hosts:
    return Hosts(hosts=[Me(player_id=h.player_id, name=h.name) for h in await accounts.hosts()])


@router.post("/api/v1/hosts", status_code=status.HTTP_201_CREATED)
async def grant_host(body: HostName, accounts: AccountsDep) -> Me:
    try:
        host = await accounts.make_host(body.name)
    except UnknownPlayerError as err:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No player has that name") from err
    except SecondFactorNeededError as err:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "A host needs an authenticator app or a passkey on their account first"
        ) from err
    return Me(player_id=host.player_id, name=host.name)


@router.delete("/api/v1/hosts/{player_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_host(player_id: uuid.UUID, accounts: AccountsDep) -> Response:
    if not await accounts.revoke_host(str(player_id)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That player is not a host")
    return Response(status_code=status.HTTP_204_NO_CONTENT)

"""HTTP API for the host role (docs/security/hosts.md). Every route needs a host's session; the API key does not open them.

* ``GET    /api/v1/hosts``              every host: ``{"hosts": [{player_id, name}]}``
* ``POST   /api/v1/hosts`` ``{name}``   make that player a host (201); 404 for an unknown name, 409 when they have no
  authenticator app or passkey yet. The first host is made on the server with ``python -m host_cli grant <name>``.
* ``DELETE /api/v1/hosts/{player_id}``  end their host role (204); 404 when they are not a host
* ``GET    /api/v1/host-actions``       the audit log, newest first: ``{"actions": [{at, actor, action, target}]}``

Granting and revoking are logged with the player's name, rather than as a bare request line.
"""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field

from auth import get_host_audit, host_only
from host_audit import Actor, HostAudit, grant_host, revoke_host
from players import AdminIsHostError, NotApprovedError, SecondFactorNeededError, UnknownPlayerError
from players_routes import AccountsDep, Me

router = APIRouter(dependencies=[Depends(host_only)])
ActorDep = Annotated[Actor, Depends(host_only)]
AuditDep = Annotated[HostAudit | None, Depends(get_host_audit)]


class HostName(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class Hosts(BaseModel):
    hosts: list[Me]


class LoggedActionOut(BaseModel):
    at: datetime
    actor: str
    action: str
    target: str | None


class LoggedActions(BaseModel):
    actions: list[LoggedActionOut]


@router.get("/api/v1/hosts")
async def list_hosts(accounts: AccountsDep) -> Hosts:
    return Hosts(hosts=[Me(player_id=h.player_id, name=h.name) for h in await accounts.hosts()])


@router.post("/api/v1/hosts", status_code=status.HTTP_201_CREATED)
async def grant(body: HostName, accounts: AccountsDep, actor: ActorDep, audit: AuditDep) -> Me:
    try:
        host = await grant_host(accounts, audit, actor, body.name)
    except UnknownPlayerError as err:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No player has that name") from err
    except NotApprovedError as err:
        raise HTTPException(status.HTTP_409_CONFLICT, "Approve the account first") from err
    except SecondFactorNeededError as err:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "A host needs an authenticator app or a passkey on their account first"
        ) from err
    return Me(player_id=host.player_id, name=host.name)


@router.delete("/api/v1/hosts/{player_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke(player_id: uuid.UUID, accounts: AccountsDep, actor: ActorDep, audit: AuditDep) -> Response:
    try:
        former = await revoke_host(accounts, audit, actor, str(player_id))
    except AdminIsHostError as err:
        raise HTTPException(status.HTTP_409_CONFLICT, "An administrator is always a host") from err
    if former is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That player is not a host")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/api/v1/host-actions")
async def list_host_actions(audit: AuditDep) -> LoggedActions:
    if audit is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "The audit log needs the catalog database")
    return LoggedActions(
        actions=[LoggedActionOut(at=a.at, actor=a.actor, action=a.action, target=a.target) for a in await audit.recent()]
    )

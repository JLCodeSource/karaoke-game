"""HTTP API of the Admin page (docs/security/hosts.md). Every route needs an administrator's session.

* ``GET  /api/v1/admin/players``                   every account: ``{"players": [{player_id, name, role, status,
  second_factor, last_sign_in}]}``
* ``POST /api/v1/admin/players/{id}/approve``      let a waiting account in (204; 409 when it is not waiting)
* ``POST /api/v1/admin/players/{id}/refuse``       delete a waiting account (204; 409 when it is not waiting)
* ``POST /api/v1/admin/players/{id}/disable``      sign the account out and shut it out; ``enable`` lets it back in

Each change is logged in the host audit log with the player's name. The only administrator left cannot be shut out.
"""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel

from auth import admin_only, get_host_audit
from host_audit import Actor, HostAudit, log_host_action
from players import LastAdminError, PlayerInfo
from players_routes import AccountsDep, PlayerDataDep

router = APIRouter(prefix="/api/v1/admin/players", dependencies=[Depends(admin_only)])
ActorDep = Annotated[Actor, Depends(admin_only)]
AuditDep = Annotated[HostAudit | None, Depends(get_host_audit)]

LAST_ADMIN = "This is the only administrator left: make another one first (host_cli promote-admin)."


class AccountOut(BaseModel):
    player_id: str
    name: str
    role: str
    status: str
    second_factor: bool
    last_sign_in: datetime | None


class AccountsOut(BaseModel):
    players: list[AccountOut]


async def target_account(player_id: uuid.UUID, accounts: AccountsDep) -> PlayerInfo:
    player = await accounts.find(str(player_id))
    if player is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such account")
    return player


Target = Annotated[PlayerInfo, Depends(target_account)]


def _done() -> Response:
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _not_waiting() -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, "That account is not waiting for approval")


@router.get("")
async def list_accounts(accounts: AccountsDep) -> AccountsOut:
    return AccountsOut(players=[AccountOut(**vars(a)) for a in await accounts.accounts_list()])


@router.post("/{player_id}/approve", status_code=status.HTTP_204_NO_CONTENT)
async def approve(target: Target, accounts: AccountsDep, actor: ActorDep, audit: AuditDep) -> Response:
    if await accounts.approve(target.player_id) is None:
        raise _not_waiting()
    await log_host_action(audit, actor, "approve account", target.name)
    return _done()


@router.post("/{player_id}/refuse", status_code=status.HTTP_204_NO_CONTENT)
async def refuse(target: Target, accounts: AccountsDep, data: PlayerDataDep, actor: ActorDep, audit: AuditDep) -> Response:
    if not target.pending:
        raise _not_waiting()
    await data.erase(target.player_id)
    await accounts.delete_account(target.player_id)
    await log_host_action(audit, actor, "refuse account", target.name)
    return _done()


async def _set_disabled(
    target: PlayerInfo, accounts: AccountsDep, actor: Actor, audit: HostAudit | None, *, disabled: bool
) -> Response:
    try:
        await accounts.set_disabled(target.player_id, disabled=disabled)
    except LastAdminError as err:
        raise HTTPException(status.HTTP_409_CONFLICT, LAST_ADMIN) from err
    await log_host_action(audit, actor, "disable account" if disabled else "enable account", target.name)
    return _done()


@router.post("/{player_id}/disable", status_code=status.HTTP_204_NO_CONTENT)
async def disable(target: Target, accounts: AccountsDep, actor: ActorDep, audit: AuditDep) -> Response:
    return await _set_disabled(target, accounts, actor, audit, disabled=True)


@router.post("/{player_id}/enable", status_code=status.HTTP_204_NO_CONTENT)
async def enable(target: Target, accounts: AccountsDep, actor: ActorDep, audit: AuditDep) -> Response:
    return await _set_disabled(target, accounts, actor, audit, disabled=False)

"""HTTP API of the Admin page (docs/security/hosts.md). Every route needs an administrator's session.

* ``GET  /api/v1/admin/players``                   every account: ``{"players": [{player_id, name, role, status,
  second_factor, last_sign_in}]}``
* ``POST /api/v1/admin/players/{id}/approve``      let a waiting account in (204; 409 when it is not waiting)
* ``POST /api/v1/admin/players/{id}/refuse``       delete a waiting account (204; 409 when it is not waiting)
* ``POST /api/v1/admin/players/{id}/disable``      sign the account out and shut it out; ``enable`` lets it back in
* ``POST /api/v1/admin/players/{id}/host``         make them a host (409 without a second factor); ``DELETE`` ends it
* ``DELETE /api/v1/admin/players/{id}/admin``      end their administrator role (they stay a host)
* ``DELETE /api/v1/admin/players/{id}/second-factor``  remove their authenticator app and passkeys, and sign them out
* ``POST /api/v1/admin/players/{id}/password``     reset it: ``{"password"}``, to hand over, to be changed at once
* ``DELETE /api/v1/admin/players/{id}``            delete the account and its data, as deleting it oneself does

Each change is logged in the host audit log with the player's name. The only administrator left cannot be shut out,
demoted, deleted or stripped of their second factor.
"""

import contextlib
import uuid
from collections.abc import Iterator
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel

from auth import admin_only, get_host_audit
from host_audit import Actor, HostAudit, grant_host, log_host_action, revoke_host
from players import AdminIsHostError, LastAdminError, NotApprovedError, PlayerInfo, SecondFactorNeededError
from players_routes import LAST_ADMIN, AccountsDep, PlayerDataDep

router = APIRouter(prefix="/api/v1/admin/players", dependencies=[Depends(admin_only)])
ActorDep = Annotated[Actor, Depends(admin_only)]
AuditDep = Annotated[HostAudit | None, Depends(get_host_audit)]


class AccountOut(BaseModel):
    player_id: str
    name: str
    role: str
    status: str
    second_factor: bool
    last_sign_in: datetime | None


class TemporaryPassword(BaseModel):
    password: str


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


@contextlib.contextmanager
def _keeping_an_administrator() -> Iterator[None]:
    """409 for a change the accounts refuse because it would leave no administrator."""
    try:
        yield
    except LastAdminError as err:
        raise HTTPException(status.HTTP_409_CONFLICT, LAST_ADMIN) from err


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
    with _keeping_an_administrator():
        await accounts.set_disabled(target.player_id, disabled=disabled)
    await log_host_action(audit, actor, "disable account" if disabled else "enable account", target.name)
    return _done()


@router.post("/{player_id}/disable", status_code=status.HTTP_204_NO_CONTENT)
async def disable(target: Target, accounts: AccountsDep, actor: ActorDep, audit: AuditDep) -> Response:
    return await _set_disabled(target, accounts, actor, audit, disabled=True)


@router.post("/{player_id}/enable", status_code=status.HTTP_204_NO_CONTENT)
async def enable(target: Target, accounts: AccountsDep, actor: ActorDep, audit: AuditDep) -> Response:
    return await _set_disabled(target, accounts, actor, audit, disabled=False)


@router.post("/{player_id}/host", status_code=status.HTTP_204_NO_CONTENT)
async def make_host(target: Target, accounts: AccountsDep, actor: ActorDep, audit: AuditDep) -> Response:
    try:
        await grant_host(accounts, audit, actor, target.name)
    except NotApprovedError as err:
        raise HTTPException(status.HTTP_409_CONFLICT, "Approve the account first") from err
    except SecondFactorNeededError as err:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "A host needs an authenticator app or a passkey on their account first"
        ) from err
    return _done()


@router.delete("/{player_id}/host", status_code=status.HTTP_204_NO_CONTENT)
async def remove_host(target: Target, accounts: AccountsDep, actor: ActorDep, audit: AuditDep) -> Response:
    try:
        former = await revoke_host(accounts, audit, actor, target.player_id)
    except AdminIsHostError as err:
        raise HTTPException(status.HTTP_409_CONFLICT, "An administrator is always a host") from err
    if former is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That player is not a host")
    return _done()


@router.delete("/{player_id}/admin", status_code=status.HTTP_204_NO_CONTENT)
async def remove_admin(target: Target, accounts: AccountsDep, actor: ActorDep, audit: AuditDep) -> Response:
    with _keeping_an_administrator():
        removed = await accounts.remove_admin(target.player_id)
    if not removed:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That player is not an administrator")
    await log_host_action(audit, actor, "demote admin", target.name)
    return _done()


@router.delete("/{player_id}/second-factor", status_code=status.HTTP_204_NO_CONTENT)
async def remove_second_factor(target: Target, accounts: AccountsDep, actor: ActorDep, audit: AuditDep) -> Response:
    with _keeping_an_administrator():
        await accounts.remove_second_factor(target.player_id)
    await log_host_action(audit, actor, "remove second factor", target.name)
    return _done()


@router.delete("/{player_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_account(
    target: Target, accounts: AccountsDep, data: PlayerDataDep, actor: ActorDep, audit: AuditDep
) -> Response:
    with _keeping_an_administrator():  # shut out first: no new sign-in or upload while the data goes
        await accounts.set_disabled(target.player_id, disabled=True)
    await data.erase(target.player_id)
    await accounts.delete_account(target.player_id)
    if actor.player_id == target.player_id:  # the log keeps a deleted player's name, and no id
        actor = Actor(actor.name)
    await log_host_action(audit, actor, "delete account", target.name)
    return _done()


@router.post("/{player_id}/password")
async def reset_password(target: Target, accounts: AccountsDep, actor: ActorDep, audit: AuditDep) -> TemporaryPassword:
    if target.player_id == actor.player_id:  # it would sign them out before they could use the new one
        raise HTTPException(status.HTTP_409_CONFLICT, "Change your own password on the Account page")
    temporary = await accounts.reset_password(target.player_id)
    await log_host_action(audit, actor, "reset password", target.name)
    return TemporaryPassword(password=temporary)

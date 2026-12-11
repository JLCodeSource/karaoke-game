"""HTTP API of the Admin page's settings (docs/security/hosts.md). Every route needs an administrator's session.

* ``GET    /api/v1/admin/settings``               ``{"acoustid_key": {"set", "source": "app" | "env" | null},
  "renaming": {"allowed", "read_only"}}``
* ``PUT    /api/v1/admin/settings/acoustid-key``  store it: ``{"key"}`` (204)
* ``DELETE /api/v1/admin/settings/acoustid-key``  forget the stored one (204); ACOUSTID_KEY applies again
* ``PUT    /api/v1/admin/settings/renaming``      allow or stop renaming music files: ``{"allowed"}`` (204)

A secret is only ever received: no answer carries it. Each change is logged in the host audit log.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, StringConstraints

from app_settings import (
    ACOUSTID_KEY,
    RENAMING,
    AppSettings,
    NoEncryptionKeyError,
    Source,
    renaming_allowed,
    secret_and_source,
)
from auth import admin_only, get_host_audit
from host_audit import Actor, HostAudit, log_host_action
from responses import no_content
from settings import music_forced_read_only

router = APIRouter(prefix="/api/v1/admin/settings", dependencies=[Depends(admin_only)])
ActorDep = Annotated[Actor, Depends(admin_only)]
AuditDep = Annotated[HostAudit | None, Depends(get_host_audit)]


def get_app_settings(request: Request) -> AppSettings | None:
    """The stored settings, or None when the app runs without a database (then only the environment applies)."""
    return getattr(request.app.state, "app_settings", None)


SettingsDep = Annotated[AppSettings | None, Depends(get_app_settings)]


class SecretState(BaseModel):
    set: bool
    source: Source | None


class RenamingState(BaseModel):
    allowed: bool
    read_only: bool  # MUSIC_READ_ONLY mounts the folder read-only, whatever is allowed here


class SettingsOut(BaseModel):
    acoustid_key: SecretState
    renaming: RenamingState


class AcoustidKey(BaseModel):
    key: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


def _stored(settings: AppSettings | None) -> AppSettings:
    if settings is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Settings need the database")
    return settings


@router.get("")
async def read_settings(settings: SettingsDep) -> SettingsOut:
    _, source = await secret_and_source(settings, ACOUSTID_KEY, "ACOUSTID_KEY")
    return SettingsOut(
        acoustid_key=SecretState(set=source is not None, source=source),
        renaming=RenamingState(allowed=await renaming_allowed(settings), read_only=music_forced_read_only()),
    )


@router.put("/acoustid-key", status_code=status.HTTP_204_NO_CONTENT)
async def store_acoustid_key(body: AcoustidKey, settings: SettingsDep, actor: ActorDep, audit: AuditDep) -> Response:
    try:
        await _stored(settings).store_secret(ACOUSTID_KEY, body.key)
    except NoEncryptionKeyError as err:
        raise HTTPException(status.HTTP_409_CONFLICT, "Set KARAOKE_API_KEY first: it encrypts stored secrets") from err
    await log_host_action(audit, actor, "set AcoustID key")
    return no_content()


@router.delete("/acoustid-key", status_code=status.HTTP_204_NO_CONTENT)
async def remove_acoustid_key(settings: SettingsDep, actor: ActorDep, audit: AuditDep) -> Response:
    await _stored(settings).remove(ACOUSTID_KEY)
    await log_host_action(audit, actor, "remove AcoustID key")
    return no_content()


class Renaming(BaseModel):
    allowed: bool


@router.put("/renaming", status_code=status.HTTP_204_NO_CONTENT)
async def set_renaming(body: Renaming, settings: SettingsDep, actor: ActorDep, audit: AuditDep) -> Response:
    await _stored(settings).store_switch(RENAMING, on=body.allowed)
    await log_host_action(audit, actor, "allow renaming files" if body.allowed else "stop renaming files")
    return no_content()

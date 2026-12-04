"""Who may use the managing routes (ingest, edits, reprocessing, deletes, the debug traces): a host or the API key.

The key is compared in constant time and never logged or echoed (tests/test_security_api_auth.py). A host is a player
given the host role who signed in with a second factor (docs/security/hosts.md).
"""

import hmac
from typing import TYPE_CHECKING, Annotated

from fastapi import Depends, Header, HTTPException, Request, status

from client_guards import same_origin
from host_audit import API_KEY_ACTOR, Actor, HostAudit, log_route_change
from players_routes import COOKIE
from settings import get_settings

if TYPE_CHECKING:
    from players import Accounts


async def require_api_key(x_api_key: str | None = Header(default=None)) -> None:
    """Reject requests without the key configured in KARAOKE_API_KEY.

    With no key configured these routes are disabled (503) rather than open.
    """
    expected = get_settings().api_key
    if expected is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Ingest is disabled: KARAOKE_API_KEY is not set"
        )
    if x_api_key is None or not hmac.compare_digest(x_api_key.encode(), expected.encode()):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing or invalid API key")


async def host_or_key(
    request: Request,
    _from_this_site: Annotated[None, Depends(same_origin)],
    x_api_key: str | None = Header(default=None),
) -> Actor:
    """Let through the API key (scripts: the batch runner, ingest) or a signed-in host's session, and say which.

    A key that is sent is always checked, so a wrong one is refused even from a host's browser. A host session counts
    only from this site's own pages, and only when it was started with the authenticator code or a passkey.
    """
    if x_api_key is not None:
        await require_api_key(x_api_key)
        return API_KEY_ACTOR
    accounts: Accounts | None = getattr(request.app.state, "accounts", None)
    host = await accounts.host_for(request.cookies.get(COOKIE)) if accounts is not None else None
    if host is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sign in as a host, or send the API key")
    return Actor(host.name, host.player_id)


async def host_only() -> Actor:
    """Stub (karaoke-security-api-key-scope): a host's session alone, without the API key."""
    raise NotImplementedError


def get_host_audit(request: Request) -> HostAudit | None:
    """The audit log, or None when the app runs without a database (then only the API key can pass the guard)."""
    return getattr(request.app.state, "host_audit", None)


async def require_host(
    request: Request,
    actor: Annotated[Actor, Depends(host_or_key)],
    audit: Annotated[HostAudit | None, Depends(get_host_audit)],
) -> Actor:
    """``host_or_key``, and every change (not a read) goes into the audit log: who, which method and path, when."""
    if request.method not in {"GET", "HEAD"}:
        await log_route_change(audit, actor, request)
    return actor

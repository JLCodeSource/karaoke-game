"""Who may use the managing routes: a host, and for the scripts' routes (ingest, reprocess, stems, import) the API key.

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


def get_host_accounts(request: Request) -> "Accounts | None":
    """The accounts that say who is a host, or None when the app runs without a database."""
    return getattr(request.app.state, "accounts", None)


async def _host_session(request: Request, accounts: "Accounts | None", refusal: str) -> Actor:
    """The host whose second-factor session this request carries; 401 with ``refusal`` when there is none."""
    host = await _signed_in_host(request, accounts)
    if host is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=refusal)
    return host


async def _signed_in_host(request: Request, accounts: "Accounts | None") -> Actor | None:
    host = await accounts.host_for(request.cookies.get(COOKIE)) if accounts is not None else None
    return Actor(host.name, host.player_id) if host is not None else None


async def host_or_key(
    request: Request,
    _from_this_site: Annotated[None, Depends(same_origin)],
    accounts: Annotated["Accounts | None", Depends(get_host_accounts)],
    x_api_key: str | None = Header(default=None),
) -> Actor:
    """Let through the API key (scripts: the batch runner, the MCP server) or a signed-in host's session, and say which.

    A key that is sent is always checked, so a wrong one is refused even from a host's browser. A host session counts
    only from this site's own pages, and only when it was started with the authenticator code or a passkey.
    """
    if x_api_key is not None:
        await require_api_key(x_api_key)
        return API_KEY_ACTOR
    return await _host_session(request, accounts, "Sign in as a host, or send the API key")


async def host_only(
    request: Request,
    _from_this_site: Annotated[None, Depends(same_origin)],
    accounts: Annotated["Accounts | None", Depends(get_host_accounts)],
) -> Actor:
    """Let through a signed-in host's session, and nothing else: the API key does not open these routes.

    Only the scripts' routes take the key (``host_or_key``). Here a sent key is ignored, so it neither opens the route
    nor stops a host's browser that still has one stored.
    """
    return await _host_session(request, accounts, "Sign in as a host")


async def admin_only(
    request: Request,
    _from_this_site: Annotated[None, Depends(same_origin)],
    accounts: Annotated["Accounts | None", Depends(get_host_accounts)],
) -> Actor:
    """Let through a signed-in administrator's second-factor session, and nothing else."""
    admin = await accounts.admin_for(request.cookies.get(COOKIE)) if accounts is not None else None
    if admin is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sign in as an administrator")
    return Actor(admin.name, admin.player_id)


async def host_if_any(request: Request, accounts: Annotated["Accounts | None", Depends(get_host_accounts)]) -> Actor | None:
    """The host signed in on this browser with a second factor, or None: for routes open to all that do more for a host."""
    return await _signed_in_host(request, accounts)


def get_host_audit(request: Request) -> HostAudit | None:
    """The audit log, or None when the app runs without a database (then only the API key can pass the guard)."""
    return getattr(request.app.state, "host_audit", None)


async def _logged(request: Request, actor: Actor, audit: HostAudit | None) -> Actor:
    """Every change (not a read) goes into the audit log: who, which method and path, when."""
    if request.method not in {"GET", "HEAD"}:
        await log_route_change(audit, actor, request)
    return actor


async def require_host(
    request: Request,
    actor: Annotated[Actor, Depends(host_only)],
    audit: Annotated[HostAudit | None, Depends(get_host_audit)],
) -> Actor:
    """``host_only``, with the audit log: every managing route but the scripts' ones."""
    return await _logged(request, actor, audit)


async def require_host_or_key(
    request: Request,
    actor: Annotated[Actor, Depends(host_or_key)],
    audit: Annotated[HostAudit | None, Depends(get_host_audit)],
) -> Actor:
    """``host_or_key`` with the audit log, for the routes scripts call: ingest, reprocess, stems, import."""
    return await _logged(request, actor, audit)

"""Who may use the managing routes (ingest, edits, reprocessing, deletes, the debug traces): a host or the API key.

The key is compared in constant time and never logged or echoed (tests/test_security_api_auth.py). A host is a player
given the host role who signed in with a second factor (docs/security/hosts.md).
"""

import hmac
from typing import TYPE_CHECKING, Annotated

from fastapi import Depends, Header, HTTPException, Request, status

from client_guards import same_origin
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


async def require_host(
    request: Request,
    _from_this_site: Annotated[None, Depends(same_origin)],
    x_api_key: str | None = Header(default=None),
) -> None:
    """Let through the API key (scripts: the batch runner, ingest) or a signed-in host's session.

    A key that is sent is always checked, so a wrong one is refused even from a host's browser. A host session counts
    only from this site's own pages, and only when it was started with the authenticator code or a passkey.
    """
    if x_api_key is not None:
        await require_api_key(x_api_key)
        return
    accounts: Accounts | None = getattr(request.app.state, "accounts", None)
    if accounts is None or await accounts.host_for(request.cookies.get(COOKIE)) is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sign in as a host, or send the API key")


host_or_key = require_host  # stub: the guard alone, without the audit log

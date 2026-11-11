"""API-key authentication for the ingest endpoint."""

import hmac

from fastapi import Header, HTTPException, status

from settings import get_settings


async def require_api_key(x_api_key: str | None = Header(default=None)) -> None:
    """Reject requests without the key configured in KARAOKE_API_KEY.

    With no key configured the ingest endpoint is disabled (503) rather than open.
    """
    expected = get_settings().api_key
    if expected is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Ingest is disabled: KARAOKE_API_KEY is not set"
        )
    if x_api_key is None or not hmac.compare_digest(x_api_key.encode(), expected.encode()):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing or invalid API key")

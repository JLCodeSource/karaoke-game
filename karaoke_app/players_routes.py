"""HTTP API for players: create an account, sign in and out, and who is signed in.

* ``POST   /api/v1/players``   ``{name, password}``: a new player, signed in at once (201)
* ``POST   /api/v1/sessions``  ``{name, password}``: sign in (401 for any wrong name or password; 429 when too many
  attempts have failed recently)
* ``DELETE /api/v1/sessions``  sign out
* ``GET    /api/v1/me``        the signed-in player, or 401

The session is an HttpOnly, SameSite=Lax cookie (Secure when the page came over HTTPS, including behind Caddy).
Requests that change something are refused when their Origin is another site.
"""

import time
from collections import defaultdict, deque
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from players import SESSION_DAYS, Accounts, BadInputError, NameTakenError, PlayerInfo

router = APIRouter()
COOKIE = "karaoke_session"


class LoginLimiter:
    """At most ``limit`` failed sign-ins per key (a name, an address) in ``window`` seconds."""

    def __init__(self, limit: int = 10, window: float = 900.0, clock=time.monotonic) -> None:
        self.limit = limit
        self.window = window
        self.clock = clock
        self._failures: dict[str, deque[float]] = defaultdict(deque)

    def retry_after(self, *keys: str) -> int | None:
        """Seconds to wait before trying again, or None when allowed."""
        now = self.clock()
        waits = []
        for key in keys:
            failures = self._failures[key]
            while failures and now - failures[0] > self.window:
                failures.popleft()
            if len(failures) >= self.limit:
                waits.append(int(self.window - (now - failures[0])) + 1)
        return max(waits) if waits else None

    def failed(self, *keys: str) -> None:
        for key in keys:
            self._failures[key].append(self.clock())

    def succeeded(self, *keys: str) -> None:
        for key in keys:
            self._failures.pop(key, None)


limiter = LoginLimiter()


class Credentials(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=1024)


class Me(BaseModel):
    player_id: str
    name: str


def get_accounts(request: Request) -> Accounts:
    accounts = getattr(request.app.state, "accounts", None)
    if accounts is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Player accounts need the catalog database")
    return accounts


AccountsDep = Annotated[Accounts, Depends(get_accounts)]


def same_origin(request: Request) -> None:
    """Refuse a state-changing request sent from another site's page (cross-site request forgery)."""
    origin = request.headers.get("origin")
    if origin and urlsplit(origin).netloc != request.headers.get("host"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Requests from other sites are not accepted")


def _secure(request: Request) -> bool:
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"


def _sign_in(response: Response, request: Request, token: str) -> None:
    response.set_cookie(
        COOKIE,
        token,
        max_age=SESSION_DAYS * 24 * 3600,
        httponly=True,
        samesite="lax",
        secure=_secure(request),
        path="/",
    )


def _me(player: PlayerInfo) -> Me:
    return Me(player_id=player.player_id, name=player.name)


@router.post("/api/v1/players", status_code=status.HTTP_201_CREATED, dependencies=[Depends(same_origin)])
async def create_player(body: Credentials, request: Request, response: Response, accounts: AccountsDep) -> Me:
    try:
        player = await accounts.register(body.name, body.password)
    except NameTakenError as err:
        raise HTTPException(status.HTTP_409_CONFLICT, "That name is taken") from err
    except BadInputError as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(err)) from err
    _sign_in(response, request, await accounts.start_session(player.player_id))
    return _me(player)


@router.post("/api/v1/sessions", dependencies=[Depends(same_origin)])
async def sign_in(body: Credentials, request: Request, response: Response, accounts: AccountsDep) -> Me:
    keys = (f"name:{body.name.strip().casefold()}", f"addr:{request.client.host if request.client else '?'}")
    wait = limiter.retry_after(*keys)
    if wait is not None:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Too many failed attempts: try again later", headers={"Retry-After": str(wait)}
        )
    player = await accounts.check_password(body.name, body.password)
    if player is None:
        limiter.failed(*keys)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong name or password")
    limiter.succeeded(keys[0])
    _sign_in(response, request, await accounts.start_session(player.player_id))
    return _me(player)


@router.delete("/api/v1/sessions", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(same_origin)])
async def sign_out(request: Request, accounts: AccountsDep) -> Response:
    await accounts.end_session(request.cookies.get(COOKIE))
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(COOKIE, path="/")
    return response


@router.get("/api/v1/me")
async def who_am_i(request: Request, accounts: AccountsDep) -> Me:
    player = await accounts.player_for(request.cookies.get(COOKIE))
    if player is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
    return _me(player)

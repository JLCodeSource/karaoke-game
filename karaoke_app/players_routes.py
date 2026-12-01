"""HTTP API for players: create an account, sign in and out, and who is signed in.

* ``POST   /api/v1/players``   ``{name, password}``: a new player, signed in at once (201)
* ``POST   /api/v1/sessions``  ``{name, password}``: sign in (401 for any wrong name or password; 429 when too many
  attempts have failed recently)
* ``DELETE /api/v1/sessions``  sign out
* ``GET    /api/v1/me``        the signed-in player, or 401
* ``GET    /api/v1/me/totp``   whether an authenticator app is on; ``POST`` starts setting one up (secret, link, QR
  code), ``POST .../confirm`` ``{code}`` switches it on, ``POST .../remove`` ``{code}`` switches it off. Once it is on,
  signing in also needs ``code``: after a right password without one the answer is 401 with ``code_required``.

The session is an HttpOnly, SameSite=Lax cookie (Secure when the page came over HTTPS, including behind Caddy).
Requests that change something are refused when their Origin is another site.
"""

import time
from collections import deque
from collections.abc import Callable
from typing import Annotated
from urllib.parse import urlsplit

import segno
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from players import SESSION_DAYS, Accounts, BadInputError, NameTakenError, PlayerInfo

router = APIRouter()
COOKIE = "karaoke_session"


class LoginLimiter:
    """At most ``limit`` failed sign-ins per key (a name, an address) in ``window`` seconds."""

    def __init__(self, limit: int = 10, window: float = 900.0, clock: Callable[[], float] = time.monotonic) -> None:
        self.limit = limit
        self.window = window
        self.clock = clock
        self._failures: dict[str, deque[float]] = {}

    def retry_after(self, *keys: str) -> int | None:
        """Seconds to wait before trying again, or None when allowed."""
        now = self.clock()
        waits = []
        for key in keys:
            failures = self._recent(key, now)
            if len(failures) >= self.limit:
                waits.append(int(self.window - (now - failures[0])) + 1)
        return max(waits) if waits else None

    def _recent(self, key: str, now: float) -> deque[float]:
        """The key's failures inside the window; a key with none is forgotten."""
        failures = self._failures.get(key, deque())
        while failures and now - failures[0] > self.window:
            failures.popleft()
        if not failures:
            self._failures.pop(key, None)
        return failures

    def failed(self, *keys: str) -> None:
        for key in keys:
            self._failures.setdefault(key, deque()).append(self.clock())

    def succeeded(self, *keys: str) -> None:
        for key in keys:
            self._failures.pop(key, None)


limiter = LoginLimiter()


def address_key(request: Request) -> str:
    """The limiter key for the caller's address: the real client's, as uvicorn resolved it from the trusted proxy."""
    return f"addr:{request.client.host if request.client else '?'}"


class Credentials(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=1024)
    code: str | None = Field(default=None, max_length=12)  # from an authenticator app, when the player has one


class Code(BaseModel):
    code: str = Field(min_length=1, max_length=12)


class TotpState(BaseModel):
    state: str  # "on", "pending" or "off"


class TotpSetup(BaseModel):
    secret: str
    uri: str
    qr_svg: str


class Me(BaseModel):
    player_id: str
    name: str


def get_accounts(request: Request) -> Accounts:
    accounts: Accounts | None = getattr(request.app.state, "accounts", None)
    if accounts is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Player accounts need the catalog database")
    return accounts


AccountsDep = Annotated[Accounts, Depends(get_accounts)]


def same_origin(request: Request) -> None:
    """Refuse a state-changing request sent from another site's page (cross-site request forgery).

    A browser says where a request came from: ``Origin`` (``null`` for a sandboxed or redirected page) and
    ``Sec-Fetch-Site``. A request with neither (curl, scripts, the batch runner) is not from a page, so it passes.
    """
    origin = request.headers.get("origin")
    cross_origin = origin is not None and (origin == "null" or urlsplit(origin).netloc != request.headers.get("host"))
    if cross_origin or request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Requests from other sites are not accepted")


def _secure(request: Request) -> bool:
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"


async def sign_in_as(response: Response, request: Request, accounts: Accounts, player_id: str) -> None:
    """Sign the browser in as the player: the session it had ends, and a new token goes into the cookie."""
    await accounts.end_session(request.cookies.get(COOKIE))  # never keep a token someone else may know
    response.set_cookie(
        COOKIE,
        await accounts.start_session(player_id),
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
    await sign_in_as(response, request, accounts, player.player_id)
    return _me(player)


@router.post("/api/v1/sessions", dependencies=[Depends(same_origin)])
async def sign_in(body: Credentials, request: Request, response: Response, accounts: AccountsDep) -> Me:
    keys = (f"name:{body.name.strip().casefold()}", address_key(request))
    wait = limiter.retry_after(*keys)
    if wait is not None:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Too many failed attempts: try again later", headers={"Retry-After": str(wait)}
        )
    player = await accounts.check_password(body.name, body.password)
    if player is None:
        limiter.failed(*keys)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong name or password")
    if await accounts.totp_state(player.player_id) == "on":
        if not body.code:
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                {"message": "Enter the code from your authenticator app", "code_required": True},
            )
        if not await accounts.check_totp(player.player_id, body.code):
            limiter.failed(*keys)
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, {"message": "Wrong or used code", "code_required": True})
    limiter.succeeded(keys[0])
    await sign_in_as(response, request, accounts, player.player_id)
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


async def current_player(request: Request, accounts: AccountsDep) -> PlayerInfo:
    player = await accounts.player_for(request.cookies.get(COOKIE))
    if player is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
    return player


PlayerDep = Annotated[PlayerInfo, Depends(current_player)]


@router.get("/api/v1/me/totp")
async def totp_state(player: PlayerDep, accounts: AccountsDep) -> TotpState:
    return TotpState(state=await accounts.totp_state(player.player_id))


@router.post("/api/v1/me/totp", dependencies=[Depends(same_origin)])
async def totp_start(player: PlayerDep, accounts: AccountsDep) -> TotpSetup:
    secret, uri = await accounts.start_totp(player.player_id, player.name)
    qr = segno.make(uri, error="m").svg_inline(scale=4, omitsize=True, dark="#111827", light="#ffffff")
    return TotpSetup(secret=secret, uri=uri, qr_svg=qr)


@router.post("/api/v1/me/totp/confirm", dependencies=[Depends(same_origin)])
async def totp_confirm(body: Code, player: PlayerDep, accounts: AccountsDep) -> TotpState:
    if not await accounts.confirm_totp(player.player_id, body.code):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That code is not right: check the app and try the next one")
    return TotpState(state="on")


@router.post("/api/v1/me/totp/remove", dependencies=[Depends(same_origin)])
async def totp_remove(body: Code, player: PlayerDep, accounts: AccountsDep) -> TotpState:
    if not await accounts.remove_totp(player.player_id, body.code):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That code is not right")
    return TotpState(state="off")

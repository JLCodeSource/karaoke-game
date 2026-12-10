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
from dataclasses import dataclass
from typing import Annotated

import segno
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from client_guards import address_key as address_key  # re-exported: other routes import these from here
from client_guards import over_https, refuse_too_many_requests
from client_guards import same_origin as same_origin
from deps import get_pitch_traces, get_recordings, get_shares
from error_handlers import refusal
from performances import Performances
from pitch_traces import PitchTraceStore
from players import (
    SESSION_DAYS,
    Accounts,
    BadInputError,
    LastAdminError,
    NameTakenError,
    PlayerInfo,
    RuleBrokenError,
)
from rate_limit import same_origin_and_limited
from recordings import RecordingStore
from settings import get_settings
from shares import ShareStore

router = APIRouter()
COOKIE = "karaoke_session"
LAST_ADMIN = "This is the only administrator left: make another one first (host_cli promote-admin)."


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


class Credentials(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=1024)
    code: str | None = Field(default=None, max_length=12)  # from an authenticator app, when the player has one


class Code(BaseModel):
    code: str = Field(min_length=1, max_length=12)


class DeleteAccount(BaseModel):
    password: str = Field(min_length=1, max_length=1024)
    code: str | None = Field(default=None, max_length=12)  # from an authenticator app, when the player has one


class ChangePassword(BaseModel):
    current_password: str = Field(min_length=1, max_length=1024)
    password: str = Field(min_length=1, max_length=1024)


class TotpState(BaseModel):
    state: str  # "on", "pending" or "off"


class TotpSetup(BaseModel):
    secret: str
    uri: str
    qr_svg: str


class Me(BaseModel):
    player_id: str
    name: str
    host: bool = False  # this session has host powers (docs/security/hosts.md); /me fills it in
    pending: bool = False  # waiting for an administrator's approval: nothing is kept for them yet
    admin: bool = False  # this session has the Admin page's powers; /me fills it in
    must_change_password: bool = False  # the password was reset: the Account page asks for a new one


def get_accounts(request: Request) -> Accounts:
    accounts: Accounts | None = getattr(request.app.state, "accounts", None)
    if accounts is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Player accounts need the catalog database")
    return accounts


AccountsDep = Annotated[Accounts, Depends(get_accounts)]


async def sign_in_as(
    response: Response, request: Request, accounts: Accounts, player_id: str, *, second_factor: bool = False
) -> None:
    """Sign the browser in as the player: the session it had ends, and a new token goes into the cookie.

    ``second_factor`` says the player proved it with the authenticator code or a passkey (a host needs that).
    """
    await accounts.end_session(request.cookies.get(COOKIE))  # never keep a token someone else may know
    response.set_cookie(
        COOKIE,
        await accounts.start_session(player_id, second_factor=second_factor),
        max_age=SESSION_DAYS * 24 * 3600,
        httponly=True,
        samesite="lax",
        secure=over_https(request),
        path="/",
    )


def refuse_if_disabled(player: PlayerInfo) -> None:
    """Called once the person has proved who they are, so it says nothing about an account to anyone else."""
    if player.disabled:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This account has been disabled.")


def _me(player: PlayerInfo, *, host: bool = False, admin: bool = False) -> Me:
    return Me(
        player_id=player.player_id,
        name=player.name,
        host=host,
        admin=admin,
        pending=player.pending,
        must_change_password=player.must_change_password,
    )


@router.post(
    "/api/v1/players",
    status_code=status.HTTP_201_CREATED,
    dependencies=same_origin_and_limited("sign-up", lambda settings: settings.rate_limit_sign_up),
)
async def create_player(body: Credentials, request: Request, response: Response, accounts: AccountsDep) -> Me:
    try:
        player = await accounts.register(body.name, body.password, pending=get_settings().sign_up_approval)
    except NameTakenError as err:
        raise HTTPException(status.HTTP_409_CONFLICT, "That name is taken") from err
    except BadInputError as err:
        detail = str(err) if isinstance(err, RuleBrokenError) else "A name and a longer password are needed"
        raise refusal(status.HTTP_422_UNPROCESSABLE_CONTENT, detail, err, "sign-up") from err
    await sign_in_as(response, request, accounts, player.player_id)
    return _me(player)


def refuse_if_limited(*keys: str) -> None:
    """Answer 429 with Retry-After when any of the keys has failed too often."""
    wait = limiter.retry_after(*keys)
    if wait is not None:
        refuse_too_many_requests("Too many failed attempts: try again later", wait)


async def require_authenticator_code(
    accounts: Accounts, player_id: str, code: str | None, keys: tuple[str, ...], refused: int
) -> bool:
    """When the player has an authenticator app on, refuse (with ``refused``) unless ``code`` is right and unused.

    A missing code only asks for one; a wrong one counts against the failure limiter under ``keys``. True when a
    code was checked, False when the player has no app.
    """
    if await accounts.totp_state(player_id) != "on":
        return False
    if not code:
        raise HTTPException(refused, {"message": "Enter the code from your authenticator app", "code_required": True})
    if not await accounts.check_totp(player_id, code):
        limiter.failed(*keys)
        raise HTTPException(refused, {"message": "Wrong or used code", "code_required": True})
    return True


@router.post("/api/v1/sessions", dependencies=[Depends(same_origin)])
async def sign_in(body: Credentials, request: Request, response: Response, accounts: AccountsDep) -> Me:
    keys = (f"name:{body.name.strip().casefold()}", address_key(request))
    refuse_if_limited(*keys)
    player = await accounts.check_password(body.name, body.password)
    if player is None:
        limiter.failed(*keys)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong name or password")
    second_factor = await require_authenticator_code(accounts, player.player_id, body.code, keys, status.HTTP_401_UNAUTHORIZED)
    limiter.succeeded(keys[0])
    refuse_if_disabled(player)
    await sign_in_as(response, request, accounts, player.player_id, second_factor=second_factor)
    return _me(player)


@router.delete("/api/v1/sessions", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(same_origin)])
async def sign_out(request: Request, accounts: AccountsDep) -> Response:
    await accounts.end_session(request.cookies.get(COOKIE))
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(COOKIE, path="/")
    return response


@router.get("/api/v1/me")
async def who_am_i(request: Request, accounts: AccountsDep) -> Me:
    token = request.cookies.get(COOKIE)
    player = await accounts.player_for(token)
    if player is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
    return _me(
        player,
        host=await accounts.host_for(token) is not None,
        admin=await accounts.admin_for(token) is not None,
    )


async def signed_in_account(request: Request, accounts: AccountsDep) -> PlayerInfo:
    """Who is signed in, waiting accounts included: for the routes that manage the account itself."""
    player = await accounts.player_for(request.cookies.get(COOKIE))
    if player is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
    return player


AccountDep = Annotated[PlayerInfo, Depends(signed_in_account)]


async def current_player(player: AccountDep) -> PlayerInfo:
    """The signed-in player, once approved and on a password of their own: for everything kept under an account."""
    if player.pending:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Your account is waiting for an administrator's approval.")
    if player.must_change_password:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Choose a new password first, on the Account page.")
    return player


PlayerDep = Annotated[PlayerInfo, Depends(current_player)]


async def signed_in_player(request: Request) -> PlayerInfo | None:
    """Who is signed in, or None: for open routes that do a little more for a player. A waiting or reset account is a guest."""
    accounts: Accounts | None = getattr(request.app.state, "accounts", None)
    player = await accounts.player_for(request.cookies.get(COOKIE)) if accounts else None
    return None if player is None or player.pending or player.must_change_password else player


MaybePlayerDep = Annotated[PlayerInfo | None, Depends(signed_in_player)]


async def prove_password(request: Request, accounts: Accounts, player: PlayerInfo, password: str) -> tuple[str, str]:
    """403 unless ``password`` is the signed-in player's, counting wrong ones like failed sign-ins: the limiter keys."""
    keys = (f"name:{player.name.casefold()}", address_key(request))
    refuse_if_limited(*keys)
    if await accounts.check_password(player.name, password) is None:
        limiter.failed(*keys)
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Wrong password")
    return keys


@router.get("/api/v1/me/totp")
async def totp_state(player: AccountDep, accounts: AccountsDep) -> TotpState:
    return TotpState(state=await accounts.totp_state(player.player_id))


@router.post("/api/v1/me/totp", dependencies=[Depends(same_origin)])
async def totp_start(player: AccountDep, accounts: AccountsDep) -> TotpSetup:
    secret, uri = await accounts.start_totp(player.player_id, player.name)
    qr = segno.make(uri, error="m").svg_inline(scale=4, omitsize=True, dark="#111827", light="#ffffff")
    return TotpSetup(secret=secret, uri=uri, qr_svg=qr)


def account_change_key(player: PlayerInfo) -> str:
    """The limiter key for the wrong proofs behind an account change (an authenticator code, a passkey to remove)."""
    return f"change:{player.player_id}"


def record_failure(*keys: str) -> None:
    """Count a failed proof under each key, on whichever limiter the app is using."""
    limiter.failed(*keys)


def record_failed_change(player: PlayerInfo) -> None:
    record_failure(account_change_key(player))


def refuse_if_too_many_changes(player: PlayerInfo) -> None:
    refuse_if_limited(account_change_key(player))


@router.post("/api/v1/me/totp/confirm", dependencies=[Depends(same_origin)])
async def totp_confirm(body: Code, player: AccountDep, accounts: AccountsDep) -> TotpState:
    refuse_if_too_many_changes(player)
    if not await accounts.confirm_totp(player.player_id, body.code):
        record_failed_change(player)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That code is not right: check the app and try the next one")
    return TotpState(state="on")


@router.post("/api/v1/me/totp/remove", dependencies=[Depends(same_origin)])
async def totp_remove(body: Code, player: AccountDep, accounts: AccountsDep) -> TotpState:
    refuse_if_too_many_changes(player)
    if not await accounts.remove_totp(player.player_id, body.code):
        record_failed_change(player)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That code is not right")
    return TotpState(state="off")


@router.post("/api/v1/me/password", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(same_origin)])
async def change_password(body: ChangePassword, request: Request, player: AccountDep, accounts: AccountsDep) -> Response:
    """Choose a new password, proving the current one; every other session of the player's ends."""
    keys = await prove_password(request, accounts, player, body.current_password)
    limiter.succeeded(keys[0])
    if body.password == body.current_password:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Choose a password different from the current one")
    try:
        await accounts.set_password(player.player_id, body.password, keep_session=request.cookies.get(COOKIE))
    except RuleBrokenError as err:
        raise refusal(status.HTTP_422_UNPROCESSABLE_CONTENT, str(err), err, "password change") from err
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _performances(request: Request) -> Performances:
    performances: Performances | None = getattr(request.app.state, "performances", None)
    if performances is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Scores on the server need the catalog database")
    return performances


@dataclass(frozen=True)
class PlayerData:
    """Every store that keeps something of a player's besides the account itself."""

    recordings: RecordingStore
    shares: ShareStore
    traces: PitchTraceStore
    performances: Performances

    async def erase(self, player_id: str) -> None:
        """Remove all of it: the recordings first, then their share links, the traces and the scores."""
        await self.recordings.delete_all(player_id)
        await self.shares.revoke_all(player_id)
        await self.traces.delete_all_for(player_id)
        await self.performances.delete_all(player_id)


def player_data(
    recordings: Annotated[RecordingStore, Depends(get_recordings)],
    shares: Annotated[ShareStore, Depends(get_shares)],
    traces: Annotated[PitchTraceStore, Depends(get_pitch_traces)],
    performances: Annotated[Performances, Depends(_performances)],
) -> PlayerData:
    return PlayerData(recordings, shares, traces, performances)


PlayerDataDep = Annotated[PlayerData, Depends(player_data)]


async def erase_account(player: PlayerInfo, accounts: Accounts, data: PlayerData) -> Response:
    """Remove everything of the player's, the account last, so a store that fails leaves them able to try again."""
    try:
        await accounts.spare_the_last_admin(player.player_id)
    except LastAdminError as err:
        raise HTTPException(status.HTTP_409_CONFLICT, LAST_ADMIN) from err
    await data.erase(player.player_id)
    await accounts.delete_account(player.player_id)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(COOKIE, path="/")
    return response


@router.delete("/api/v1/me", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(same_origin)])
async def delete_account(
    body: DeleteAccount,
    request: Request,
    player: AccountDep,
    accounts: AccountsDep,
    data: PlayerDataDep,
) -> Response:
    """Delete the signed-in player and all of their data, once they prove it is them with their password again.

    The proof is the one sign-in asks for (the password, then the authenticator code when the app is on), and wrong ones
    count against the same limiter, so a borrowed session cannot be used to guess the password.
    """
    keys = await prove_password(request, accounts, player, body.password)
    await require_authenticator_code(accounts, player.player_id, body.code, keys, status.HTTP_403_FORBIDDEN)
    limiter.succeeded(keys[0])
    return await erase_account(player, accounts, data)

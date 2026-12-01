"""Passkeys: add one while signed in, then sign in with the device alone (fingerprint, face or PIN).

* ``POST /api/v1/me/passkeys/options``   options for navigator.credentials.create()
* ``POST /api/v1/me/passkeys``           ``{credential}``: its answer; the passkey is added
* ``GET  /api/v1/me/passkeys``           the player's passkeys; ``POST .../{id}/remove`` removes one
* ``POST /api/v1/passkeys/options``      options for navigator.credentials.get() (no name needed)
* ``POST /api/v1/passkeys/sign-in``      ``{credential}``: its answer; signs in
* ``POST /api/v1/me/delete/options``     options to confirm deleting the account with one of the player's passkeys
* ``POST /api/v1/me/delete/passkey``     ``{credential}``: its answer; the account and its data are deleted (204)

Browsers only offer passkeys on a secure page whose address is a name: ``localhost``, or a domain over HTTPS (not a
bare IP address). The relying party is the page's host name and the origin must match it, so another site's answer
is refused. Each challenge is single-use and expires after five minutes.
"""

import json
import secrets
import time
from collections import OrderedDict
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.exceptions import InvalidAuthenticationResponse, InvalidRegistrationResponse
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from client_guards import refuse_too_many_requests
from deps import get_pitch_traces, get_recordings
from performances import Performances
from pitch_traces import PitchTraceStore
from players_routes import (
    AccountsDep,
    Me,
    PlayerDep,
    _me,
    _performances,
    _secure,
    account_change_key,
    address_key,
    erase_account,
    limiter,
    refuse_if_too_many_changes,
    same_origin,
    sign_in_as,
)
from recordings import RecordingStore

router = APIRouter()
CHALLENGE_SECONDS = 300
MAX_PENDING = 10_000  # unanswered challenges kept at once
RP_NAME = "Karaoke"


class Challenges:
    """Challenges handed out and not yet answered; each can be used once, within CHALLENGE_SECONDS.

    Anyone may ask for sign-in options, so at most MAX_PENDING are kept: the oldest go first.
    """

    def __init__(self) -> None:
        self._issued: OrderedDict[str, tuple[float, str]] = OrderedDict()  # challenge -> (time, what it is for); oldest first

    def issue(self, purpose: str) -> bytes:
        now = time.monotonic()
        while self._issued and (
            len(self._issued) >= MAX_PENDING or now - next(iter(self._issued.values()))[0] >= CHALLENGE_SECONDS
        ):
            self._issued.popitem(last=False)
        challenge = secrets.token_bytes(32)
        self._issued[bytes_to_base64url(challenge)] = (now, purpose)
        return challenge

    @staticmethod
    def _expired(issued: tuple[float, str], now: float) -> bool:
        return now - issued[0] >= CHALLENGE_SECONDS

    def take(self, challenge: str, purpose: str) -> bytes | None:
        issued = self._issued.pop(challenge, None)
        if issued is None or issued[1] != purpose or self._expired(issued, time.monotonic()):
            return None
        return base64url_to_bytes(challenge)


challenges = Challenges()


class CredentialBody(BaseModel):
    credential: dict[str, Any]


def _relying_party(request: Request) -> tuple[str, str]:
    """(rp_id, origin) for this page: its host name, and scheme://host as the browser sees it."""
    host = request.headers.get("host", "localhost")
    scheme = "https" if _secure(request) else request.url.scheme
    return host.rsplit(":", 1)[0] if not host.startswith("[") else host, f"{scheme}://{host}"


def _challenge_in(credential: dict[str, Any]) -> str:
    try:
        client_data = json.loads(base64url_to_bytes(credential["response"]["clientDataJSON"]))
        return str(client_data["challenge"])
    except (KeyError, ValueError, TypeError) as err:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Not a passkey answer") from err


def _credential_id_in(credential: dict[str, Any]) -> str:
    """The id of the passkey that answered, as the device names it."""
    return str(credential.get("rawId") or credential.get("id") or "")


async def _own_passkeys(accounts: AccountsDep, player_id: str) -> list[PublicKeyCredentialDescriptor]:
    return [
        PublicKeyCredentialDescriptor(id=base64url_to_bytes(p["credential_id"])) for p in await accounts.passkeys(player_id)
    ]


@router.post("/api/v1/me/passkeys/options", dependencies=[Depends(same_origin)])
async def passkey_registration_options(request: Request, player: PlayerDep, accounts: AccountsDep) -> Response:
    rp_id, _ = _relying_party(request)
    existing = await _own_passkeys(accounts, player.player_id)
    options = generate_registration_options(
        rp_id=rp_id,
        rp_name=RP_NAME,
        user_name=player.name,
        user_id=bytes.fromhex(player.player_id.replace("-", "")),
        challenge=challenges.issue(f"add:{player.player_id}"),
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED, user_verification=UserVerificationRequirement.PREFERRED
        ),
        exclude_credentials=existing,
    )
    return Response(options_to_json(options), media_type="application/json")


@router.post("/api/v1/me/passkeys", dependencies=[Depends(same_origin)])
async def add_passkey(body: CredentialBody, request: Request, player: PlayerDep, accounts: AccountsDep) -> dict[str, Any]:
    rp_id, origin = _relying_party(request)
    expected = challenges.take(_challenge_in(body.credential), f"add:{player.player_id}")
    if expected is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That request has expired: try adding the passkey again")
    try:
        verified = verify_registration_response(
            credential=body.credential, expected_challenge=expected, expected_rp_id=rp_id, expected_origin=origin
        )
    except InvalidRegistrationResponse as err:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The passkey could not be checked") from err
    await accounts.add_passkey(
        player.player_id,
        bytes_to_base64url(verified.credential_id),
        bytes_to_base64url(verified.credential_public_key),
        verified.sign_count,
    )
    return {"passkeys": await accounts.passkeys(player.player_id)}


@router.get("/api/v1/me/passkeys")
async def list_passkeys(player: PlayerDep, accounts: AccountsDep) -> dict[str, Any]:
    return {"passkeys": await accounts.passkeys(player.player_id)}


@router.post("/api/v1/me/passkeys/{row_id}/remove", dependencies=[Depends(same_origin)])
async def remove_passkey(row_id: str, player: PlayerDep, accounts: AccountsDep) -> dict[str, Any]:
    refuse_if_too_many_changes(player)
    try:
        removed = await accounts.remove_passkey(player.player_id, row_id)
    except ValueError:
        removed = False
    if not removed:
        limiter.failed(account_change_key(player))
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such passkey")
    return {"passkeys": await accounts.passkeys(player.player_id)}


@router.post("/api/v1/passkeys/options", dependencies=[Depends(same_origin)])
async def passkey_sign_in_options(request: Request) -> Response:
    rp_id, _ = _relying_party(request)
    options = generate_authentication_options(
        rp_id=rp_id, challenge=challenges.issue("sign-in"), user_verification=UserVerificationRequirement.PREFERRED
    )
    return Response(options_to_json(options), media_type="application/json")


@router.post("/api/v1/passkeys/sign-in", dependencies=[Depends(same_origin)])
async def passkey_sign_in(body: CredentialBody, request: Request, response: Response, accounts: AccountsDep) -> Me:
    address = address_key(request)
    wait = limiter.retry_after(address)
    if wait is not None:
        refuse_too_many_requests("Too many failed attempts", wait)
    refused = HTTPException(status.HTTP_401_UNAUTHORIZED, "That passkey was not accepted")
    expected = challenges.take(_challenge_in(body.credential), "sign-in")
    found = await accounts.find_passkey(_credential_id_in(body.credential))
    if expected is None or found is None:
        limiter.failed(address)
        raise refused
    player, stored = found
    rp_id, origin = _relying_party(request)
    try:
        verified = verify_authentication_response(
            credential=body.credential,
            expected_challenge=expected,
            expected_rp_id=rp_id,
            expected_origin=origin,
            credential_public_key=base64url_to_bytes(stored["public_key"]),
            credential_current_sign_count=int(stored["sign_count"]),
        )
    except InvalidAuthenticationResponse as err:
        limiter.failed(address)
        raise refused from err
    await accounts.update_sign_count(stored["row"], verified.new_sign_count)
    await sign_in_as(response, request, accounts, player.player_id)
    return _me(player)


@router.post("/api/v1/me/delete/options", dependencies=[Depends(same_origin)])
async def passkey_delete_options(request: Request, player: PlayerDep, accounts: AccountsDep) -> Response:
    owned = await _own_passkeys(accounts, player.player_id)
    if not owned:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This account has no passkey")
    rp_id, _ = _relying_party(request)
    options = generate_authentication_options(
        rp_id=rp_id,
        challenge=challenges.issue(f"delete:{player.player_id}"),
        allow_credentials=owned,
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    return Response(options_to_json(options), media_type="application/json")


@router.post("/api/v1/me/delete/passkey", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(same_origin)])
async def delete_account_with_passkey(
    body: CredentialBody,
    request: Request,
    player: PlayerDep,
    accounts: AccountsDep,
    recordings: Annotated[RecordingStore, Depends(get_recordings)],
    traces: Annotated[PitchTraceStore, Depends(get_pitch_traces)],
    performances: Annotated[Performances, Depends(_performances)],
) -> Response:
    """Delete the signed-in player's account and data, confirmed by an answer from one of their own passkeys."""
    address = address_key(request)
    wait = limiter.retry_after(address)
    if wait is not None:
        refuse_too_many_requests("Too many failed attempts", wait)
    refused = HTTPException(status.HTTP_403_FORBIDDEN, "That passkey was not accepted")
    expected = challenges.take(_challenge_in(body.credential), f"delete:{player.player_id}")
    found = await accounts.find_passkey(_credential_id_in(body.credential))
    if expected is None or found is None or found[0].player_id != player.player_id:
        limiter.failed(address)
        raise refused
    rp_id, origin = _relying_party(request)
    try:
        verify_authentication_response(
            credential=body.credential,
            expected_challenge=expected,
            expected_rp_id=rp_id,
            expected_origin=origin,
            credential_public_key=base64url_to_bytes(found[1]["public_key"]),
            credential_current_sign_count=int(found[1]["sign_count"]),
            require_user_verification=True,
        )
    except InvalidAuthenticationResponse as err:
        limiter.failed(address)
        raise refused from err
    return await erase_account(player, accounts, recordings, traces, performances)

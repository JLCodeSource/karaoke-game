"""Make the e2e stack's host for the browser tests, and print its sign-in as shell exports.

    eval "$(python3 scripts/e2e_host.py API_URL -- COMPOSE_COMMAND...)"

A host is a player with an authenticator app (TOTP) and the host role, and only the app's command line can grant the first
one (docs/security/hosts.md). This signs a player up through the API, turns their authenticator on with a code it works out
itself, and grants the role with host_cli in the stack's app container. It then waits for the next code step, so the code it
used is never the one the tests sign in with (a code is accepted once). The browser tests read E2E_HOST_NAME,
E2E_HOST_PASSWORD and E2E_HOST_TOTP (frontend/e2e/harness/fixtures.mjs, seed.host). Standard library only.
"""

import base64
import hashlib
import hmac
import http.cookiejar
import json
import secrets
import shlex
import struct
import subprocess
import sys
import time
import urllib.request

STEP = 30  # seconds per code, as pyotp checks them
NAME = "E2E Host"


def totp(secret: str, at: float) -> str:
    """The six-digit authenticator code for SECRET (base32) at unix time AT."""
    key = base64.b32decode(secret.upper() + "=" * (-len(secret) % 8))
    mac = hmac.new(key, struct.pack(">Q", int(at // STEP)), hashlib.sha1).digest()
    offset = mac[-1] & 0x0F
    return f"{(struct.unpack('>I', mac[offset : offset + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def grant_command(compose: list[str], name: str) -> list[str]:
    """The command that makes NAME a host in the stack COMPOSE names."""
    return [*compose, "exec", "-T", "karaoke-app", "/app/.venv/bin/python", "-m", "host_cli", "grant", name]


def _post(opener: urllib.request.OpenerDirector, url: str, body: object) -> dict[str, object]:
    request = urllib.request.Request(  # noqa: S310 -- the e2e stack's own http URL
        url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST"
    )
    with opener.open(request, timeout=30) as response:
        answer: dict[str, object] = json.load(response)
        return answer


def main(argv: list[str]) -> int:
    api, separator, *compose = argv
    if separator != "--" or not compose:
        print("usage: e2e_host.py API_URL -- COMPOSE_COMMAND...", file=sys.stderr)
        return 2
    password = secrets.token_hex(16)
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    _post(opener, f"{api}/api/v1/players", {"name": NAME, "password": password})
    secret = str(_post(opener, f"{api}/api/v1/me/totp", {})["secret"])
    _post(opener, f"{api}/api/v1/me/totp/confirm", {"code": totp(secret, time.time())})
    used = time.time() // STEP
    subprocess.run(grant_command(compose, NAME), check=True, stdout=subprocess.DEVNULL)  # noqa: S603 -- our own compose
    time.sleep(max(0.0, (used + 1) * STEP - time.time() + 0.5))  # the tests' first code is from a later step
    for variable, value in (("E2E_HOST_NAME", NAME), ("E2E_HOST_PASSWORD", password), ("E2E_HOST_TOTP", secret)):
        print(f"export {variable}={shlex.quote(value)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

# Logs and error responses: audit and fixes

Bead `karaoke-security-logging-and-pii`, part of the security sweep (`karaoke-security-sweep`).
Code: `shared/utils/logger.py`, `karaoke_app/error_handlers.py`, `karaoke_app/main.py`.
Tests: `tests/shared/test_logger_redaction.py`, `karaoke_app/tests/test_security_errors.py`.

## What the services log

Every service logs through `shared.utils.logger.logger` (stdout, INFO), plus uvicorn's own access and error logs.
A read of every `logger.*` call in the game server, the separation and notes services and `shared/` found:

| Item | Result |
| --- | --- |
| E-mail addresses, player names | Never logged by a call site (sign-in and players log nothing). |
| Tokens, API keys, session cookies | Not logged by a call site. **uvicorn's access log wrote the phone WebSocket URL with `?token=`** and every client address. Fixed below. |
| Lyrics | Never logged. |
| Song ids | Logged (`lyrics for <id>: <status>`): an opaque id, kept. |
| File and object paths | Logged at INFO by the separation and notes services and the shared MinIO helpers (`Uploading ... to bucket/key`, temp-file paths). Paths inside the containers, not the host. Kept: they are what an operator debugs with, and those services are not reachable from outside. Follow-up `karaoke-security-log-paths-and-dumps`. |
| IP addresses | Only in uvicorn's access log (the real client's, from Caddy). Now masked. |
| Message dumps | `shared/utils/redpanda.py` logs whole event messages at DEBUG (off at INFO). Follow-up, same bead as above. |

## Fixes

**The shared logger redacts every record** (`RedactingFilter`, attached to the `karaoke` logger), message and traceback alike, so no
call site needs editing:

- the value of anything named like a token, API key, secret, password, session id, cookie or `Authorization`
  (`token=abc`, `"api_key": "abc"`, `X-API-Key: abc`, `Cookie: session=abc`) becomes `[redacted]`;
- `Bearer <credential>` becomes `Bearer [redacted]`;
- e-mail addresses become `[email]`;
- the last part of an IPv4 address is masked (`192.168.1.57` becomes `192.168.1.x`).

Nothing else changes, tracebacks included. `redact_uvicorn_logs()` (called when the game server is made) attaches
the filter to `uvicorn.access` (each argument redacted on its own, because uvicorn's formatter unpacks them) and
`uvicorn.error`. uvicorn's own log setup keeps the filters.

The separation and notes services log through the same logger. They do not call `redact_uvicorn_logs()`: they are
internal, nothing outside the compose network reaches them, and their access lines hold no tokens.

**Error responses are generic** (`error_handlers.py`, registered by `make_app`):

- An unhandled error is `500 {"detail": "Internal server error", "error_id": "<12 hex>"}`. The same id is logged with the
  traceback (redacted), so an operator finds the cause and the caller learns nothing.
- A 5xx `HTTPException` raised `from` a caught error (for example `Could not queue processing: {err}`, which names the
  broker's host) answers with its status phrase only. A 4xx one, or a 5xx a route wrote for the caller
  (`KARAOKE_API_KEY is not set`), keeps its message.
- A validation error (422) says which field is wrong and why (`type`, `loc`, `msg`), without the value sent: the old
  body echoed passwords back.
- `/docs`, `/redoc` and `/openapi.json` are off by default (`karaoke-security-docs-exposure`); debug is off, so Starlette
  never renders a traceback page.

## Not fixed here (other files, raised as beads)

- `karaoke-security-error-detail-call-sites`: 4xx details built from `str(err)` (`api.py`, `queue_routes.py`,
  `performances_routes.py`, `players_routes.py`) and job errors stored as `"{type}: {err}"` (`lyrics_jobs.py`,
  `cover_backfill.py`) and returned by the API. The handler covers 5xx only.
- `karaoke-security-log-paths-and-dumps`: path and message-dump logging above.

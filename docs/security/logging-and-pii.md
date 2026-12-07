# Logs and error responses: audit and fixes

Beads `karaoke-security-logging-and-pii`, `karaoke-security-error-detail-call-sites`, `karaoke-security-log-paths-and-dumps` and
`karaoke-security-csp-app`, part of the security sweep (`karaoke-security-sweep`).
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
| File and object paths | Were logged at INFO by the separation and notes services and the shared MinIO helpers (bucket keys, temp-file paths). **Fixed below**: they log ids, sizes and counts. |
| IP addresses | Only in uvicorn's access log (the real client's, from Caddy). Now masked. |
| Message dumps | Were logged whole (sent events, emitted messages, unparseable messages, a finished command's result with its notes, an invalid command's input). **Fixed below.** |

## Fixes

**The shared logger redacts every record** (`RedactingFilter`, attached to the `karaoke` logger), message and traceback alike, so no
call site needs editing:

- the value of anything named like a token, API key, secret, password, session id, cookie or `Authorization`
  (`token=abc`, `"api_key": "abc"`, `X-API-Key: abc`, `Cookie: session=abc`) becomes `[redacted]`;
- `Bearer <credential>` becomes `Bearer [redacted]`;
- e-mail addresses become `[email]`;
- the last part of an IPv4 address is masked (`192.0.2.57` becomes `192.0.2.x`).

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

## Error details and job errors

No response body carries the text of a caught error, a path or the input the caller sent:

- `error_handlers.refusal(status, detail, err, what)` builds the `HTTPException` a route raises when a lower layer
  refuses. `detail` is a fixed sentence written for the caller; `err` goes to the log with its traceback, and `what`
  names the request or job with its id (`queue add of <song id>`, `align of <song id>`), so an operator finds it from
  the id the caller already has. Used for the 4xx details in `api.py`, `queue_routes.py`, `performances_routes.py`
  and `players_routes.py`, and for the three "could not queue processing" answers.
- A failed backfill job (`lyrics_jobs.py`) stores `The job failed; the server log says why`, and a cover that failed
  (`cover_backfill.py`) answers `The cover could not be fetched; the server log says why`. The exception, with the job
  or song id, is logged by `logger.exception`. Both used to store `Type: text of the exception`, which the API returned.
- Tests: `karaoke_app/tests/test_security_error_details.py`, `test_lyrics_jobs.py`, `test_cover_backfill.py`.

## Log hygiene

The services and the shared helpers log ids (song, request, job, user), counts, sizes and kinds. They do not log:

- file paths, temp-file paths or bucket/object keys (the separation and notes services, `shared/utils/minio.py`);
- whole messages or events (producers, command handlers, `shared/utils/redpanda.py`), a finished command's result, or
  pydantic's validation text, which repeats the rejected input (an invalid command logs the topic and the number of
  invalid fields).

A lookup log names the host of the service, the status or the error class (`lookup at lrclib.net failed (ConnectError)`),
never the URL (its query holds the title and artist). A failed object removal names the bucket and the error class. A
separation error says what failed and the error class (`Failed to separate audio for song <id> (RuntimeError)`), not the
text of the cause or a path; the cause stays attached to the exception. A failure is logged at ERROR with the error class only; its traceback (whose
text can hold a path) is logged at DEBUG, which the services do not enable.

Tracebacks are unchanged (they carry paths of the code, redacted for secrets). Tests use the shared logger's capture,
the `logged` fixture of `shared/testing/logs.py`: `tests/shared/test_logs_hold_no_paths.py`,
`separation_service/tests/test_logs_hold_no_paths.py` (the engine logs the model name, the error class and the quality, never the model directory or the audio path), `notes_service/tests/test_logs_hold_no_paths.py`.

## The policy from the app

The player is also served straight from the app on its plain-HTTP port (no Caddy). `karaoke_app/security_headers.py`
adds the same `Content-Security-Policy` and `X-Frame-Options: SAMEORIGIN` to every HTTP answer, errors and static files
included (the outermost middleware). Caddy sets the same two headers and replaces them. The app cannot read
`ops/Caddyfile` at run time (it is not in the image), so `karaoke_app/tests/test_security_csp.py` reads the Caddyfile
and `frontend/e2e/csp.txt` and fails if the app's copy differs.

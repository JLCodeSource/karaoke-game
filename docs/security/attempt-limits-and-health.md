# Security: authenticator and passkey attempt limits, and the health pages

Beads `karaoke-security-totp-attempt-limit` and `karaoke-security-health-detail`, part of `karaoke-security-sweep`.

## Attempt limits on account changes

| Route | Before | Now |
| --- | --- | --- |
| `POST /api/v1/me/totp/confirm` | Unlimited wrong codes | Wrong code counts a failure; over the limit: 429 with `Retry-After` |
| `POST /api/v1/me/totp/remove` | Unlimited wrong codes | Same |
| `POST /api/v1/me/passkeys/{id}/remove` | Unlimited tries | An unknown passkey id counts a failure; over the limit: 429 |

- **One key per player** (`change:<player id>`) on the existing `LoginLimiter` in `players_routes.py`: 10 failures in
  15 minutes, like sign-in. The three routes share it, so guessing across them does not multiply the tries.
- **The check runs first.** Once over the limit even a right code, or the real passkey id, gets 429 until the window
  passes. Tests: `test_totp.py` (confirm and remove: under the limit, over it, a right code still waits) and
  `test_passkeys.py` (removal).
- Needs a signed-in session already, so the risk was low; a borrowed screen could otherwise guess the six-digit code.
- Passkey routes now reach the limiter through `players_routes` helpers (`refuse_if_limited`, `record_failure`), not
  their own import of it. Before, tests that swap the limiter missed the passkey routes, and failures leaked between tests.

## Health pages

- The separator's open `/health` returned `device`, `cuda_available` and `gpu_name`. It now returns `status` and
  `service` only (`test_public_health_hides_the_gpu`, `test_public_health_has_only_the_allowed_keys_on_the_cpu`).
- **Nothing reads the detail**: the compose healthcheck, e2e tests, scripts and front end only look at `status`. So no
  new authenticated route was added. The device is still in the separator's log when the model loads
  (`Separation device: ...`), which is where an operator checks whether a GPU image fell back to the CPU.
- `notes_service` returns `status`, `service`, `service_status` and `service_message` (whether its handler is running);
  `karaoke_app` returns `status` and `service`. Both are pinned by an exact-keys test.

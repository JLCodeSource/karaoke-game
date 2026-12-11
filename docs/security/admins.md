# Administrators: accounts, approvals and the Admin page

Bead `karaoke-admin-role`. An **administrator** sits above hosts ([hosts.md](hosts.md)): an administrator is always a
host too, and also manages the accounts.

Code: `players.py` (the role, account states), `auth.admin_only` (the guard), `admin_routes.py` (HTTP), `host_cli.py`
(command line), `frontend/admin.html`. Tests: `tests/test_admin.py`, `tests/test_admin_routes.py`,
`tests/test_sign_up_approval.py`, `frontend/tests/admin-page.test.ts`, `frontend/e2e/specs/approval.spec.mjs`.

## Making the first administrator

Sign up on the account page, turn on an authenticator app or add a passkey, then on the server:

```bash
docker compose exec karaoke-app /app/.venv/bin/python -m host_cli promote-admin <name>
```

That also approves the account and makes it a host. `demote-admin <name>` ends the role and leaves them a host. Both are
written to the host audit log as `command line`. Only the command line makes administrators.

As for a host, an administrator's powers need a sign-in with the authenticator code or a passkey, and they stop the
moment the role or the second factor goes.

## Sign-up approval

`SIGN_UP` in `.env` says who may use a new account:

| Value | A new account |
| --- | --- |
| `open` (default) | works at once |
| `approval` | waits until an administrator approves it |

A waiting account can sign in, set up a second factor and delete itself. Anything kept under an account (scores,
recordings, ratings, pitch traces) answers `403 Your account is waiting for an administrator's approval.`, it cannot be
made a host, and the pages treat its browser as a guest's: it can queue and sing, and the guest scores can be claimed
once it is approved. Accounts that existed before approval count as approved. Any other value stops the app, so a typing
mistake cannot leave sign-up open.

## The Admin page

`admin.html` (linked in the header for an administrator) lists every account with its role, status and last sign-in.
Every route under `/api/v1/admin/players` needs an administrator's session; the API key and a host's session do not open
them.

| Action | What happens | In the audit log |
| --- | --- | --- |
| Approve / Refuse | a waiting account is let in, or deleted | `approve account`, `refuse account` |
| Disable / Enable | disabling ends its sessions and refuses its password and passkeys | `disable account`, `enable account` |
| Make host / Remove host | as the hosts routes; needs an approved account with a second factor | `grant host`, `revoke host` |
| Remove administrator | the player stays a host | `demote admin` |
| Reset password | a random password is shown once; every session ends, and the player must choose their own at the next sign-in | `reset password` |
| Remove second factor | for a lost phone: the authenticator app and every passkey go, and the player is signed out | `remove second factor` |
| Delete | the account and everything of theirs, as when a player deletes it themself | `delete account` |

The log keeps these as long as host grants (`HOST_AUDIT_KEEP_GRANTS_DAYS`), with the account's name and never a
password.

**Settings.** The same page holds settings that used to be `.env` values. So far: the **AcoustID key** and **renaming music files**
(`/api/v1/admin/settings`, administrator only). It is encrypted with a key derived from `KARAOKE_API_KEY` and stored in
the database; no answer carries it back, and the page only says whether one is set. `ACOUSTID_KEY` in `.env` applies
when none is saved. If `KARAOKE_API_KEY` changes, the stored key can no longer be read: save it again. The log records
`set AcoustID key` and `remove AcoustID key`.

Renaming is the one write the game can make to the music folder. It is **off until an administrator allows it**
(`PUT /api/v1/admin/settings/renaming`; the log records `allow renaming files` and `stop renaming files`). The folder is
mounted read-write by default, and the app refuses every write while the switch is off. `MUSIC_READ_ONLY=true` in `.env`
mounts it read-only whatever the switch says, and the page names that as the reason; `MUSIC_READ_ONLY=false` only makes
the switch start on, before anyone chooses.

**The only administrator is protected.** The last one who can sign in cannot be disabled, demoted, deleted (on the Admin
page or the account page) or stripped of their second factor (`409`). Make another administrator first. An
administrator cannot reset their own password here: they change it with `POST /api/v1/me/password`.

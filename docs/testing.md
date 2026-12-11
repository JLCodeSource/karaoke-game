# Testing and the coverage gate

`scripts/test-changed.sh` is the one entry point: the pre-push hook runs it, and CI's full job runs it with
`--images --e2e`. It lints, type-checks and tests whatever the branch changed (`TEST_EVERYTHING=1` runs it all), on
real servers (one MinIO, one Redpanda, and karaoke_app's own Postgres).

## What a run compares against, and running twice at once

- **Base.** A run diffs against `origin/dev` (`BASE=<ref>` overrides it), so a branch cut from `dev`, or a push into
  `dev`, runs only the areas it changed. The full level (`--images` or `--e2e`, as CI runs it on the `dev` → `main` PR)
  diffs against `origin/main`. `scripts/test-changed.sh --plan` prints the base, the compose project and the areas
  without running anything.
- **Several runs at once.** Full checks, e2e included, run side by side on one machine: each has its own compose project
  (`karaoke-ci-<worktree>-<pid>-<n>`) with Docker's own pick of subnet, its own throwaway MinIO and Redpanda, its own
  host ports and its own `TMPDIR` (`karaoke-run.<pid>.<pid namespace inode>.<random>`, removed when the run ends).
  `tests/test_two_stacks.py` brings two stacks up at once to prove it, and `tests/test_test_isolation.py` keeps fixed
  ports out of the tests. No run takes the GPU: the suites run with `CUDA_VISIBLE_DEVICES=` empty, so the checks no
  longer take `/tmp/karaoke-gpu.lock` (still use it for real GPU work).
- **Test slots, and admission by load.** Runs take a slot before they start test servers or compose stacks, and how many
  do at once follows the machine at the time. A run on its own always starts. Another starts beside it only while the
  1-minute load average leaves room for the 6 it will add under 1 per core, 12 GiB of memory is free, and the last run was admitted at least 60 seconds
  ago, so that its load shows (`machine_has_room`, `may_start`). `KARAOKE_TEST_SLOTS` is the hard upper bound, by default
  one per 6 cores and per 16 GiB of memory, at least one (`default_slots`). Slot N is an `flock` on
  `/tmp/karaoke-fullcheck.lock.N` (`KARAOKE_FULLCHECK_LOCK` sets the part before `.N`). Lint, the MCP server's suite and
  the player's unit tests need no slot and start first. A run that must wait prints
  `test-changed: waiting for room to start` once, and holds its slot to the end. Run the script directly, in no `flock`.
  The load limit is there because two runs passed at about 1.25 per core and four failed browser tests at 3.5.
- **Deleting scratch folders.** Remove only what your own `mktemp` made, through the variable it filled:
  `scratch=$(mktemp -d) && export TMPDIR=$scratch && trap 'rm -rf -- "$scratch"' EXIT`, never `rm -rf "$TMPDIR"`. The
  script removes its folders with `remove_scratch`, which refuses any other name.
- **Lock files cleared from `/tmp`.** A slot whose file was deleted stays held while its run has it open, and a waiting
  run whose ticket was deleted writes it again. Runs from branches with the older scripts see neither.
- **First come, first served.** A run that has to wait takes a numbered ticket, and only the oldest ticket's run may take
  a slot, so a later run never overtakes it; no run adds shards while one waits. A ticket left by a run that died is
  removed. Runs from branches with the older scripts take no ticket.
- **Browser shards.** The browser specs share one stack's state, so to run side by side they get a stack each: up to
  three, each admitted as a run is, with a slot of its own, once the first stack is up (`take_shard_slots`), one on a
  small CI runner. Each stack's separator is held to the cores over the slot count (`E2E_SEPARATOR_CPUS`). Admission
  bounds what starts, not what is already going. `KARAOKE_E2E_SHARDS` sets the number. `scripts/e2e_shards.py` splits the specs by the time each took
  (`frontend/e2e/durations.json`; update it when a spec's time changes much), giving the first shard less because its
  stack runs the Python pipeline tests first. The browser tools are installed once, each shard writes
  `frontend/e2e-results/<shard>/`, and a failing shard fails the run after the others finish.
- **Limits of admission.** It is a soft bound; the separator's `cpus` cap is the hard one, and no whole run has a CPU
  quota. A run admitted in a quiet moment gets heavier later, when its builds and stacks start. A run from a branch with
  the older scripts takes no slot and counts only through the load it makes. `KARAOKE_E2E_SHARDS` starts that many stacks
  whatever the load, taking what slots are free.
- **Benchmarks.** A test that asserts how long something takes (the Redpanda throughput tests) is marked
  `@pytest.mark.slow`: a machine shared with other runs can't promise a time. Only the release level (`--images`, as CI's
  full job runs it on a quiet runner) runs them; the runs below it, `--e2e` on its own included, leave them out.
- **Sections side by side.** Inside one run, the MCP server's suite, the player, each service, shared and utils, the
  root tests and the e2e pipeline run in parallel, `KARAOKE_TEST_JOBS` at once (default: the slot count; 1 runs them in
  turn). Each section's output is kept in its own log and printed whole when it ends, with the time it took. Every
  section finishes even when another fails; the run then ends with `test-changed: failed sections: <names>`. Lint runs
  before them and the coverage gate after, per area as before.
- **Ports below the ephemeral range.** Test servers and e2e stacks take their host ports from `shared/testing/ports.py`,
  which picks free ports from 30000 up to the kernel's ephemeral range (`/proc/sys/net/ipv4/ip_local_port_range`, 32768 by
  default: about 2,700 ports). Each picked port is claimed for its run (`/tmp/karaoke-ports-<uid>/<port>`,
  `KARAOKE_PORT_CLAIMS` moves it) until that process dies, because an e2e run binds its ports only after building its
  images. A port-0 pick comes from that range, which outgoing connections and other programs share, so
  it could be taken before docker bound it ("address already in use"), and on a busy machine it was. The bands below are
  shared out between the projects that test on the same machine; keep them apart:

  | Ports | Used by |
  |---|---|
  | below 20000 | the live stack's default host ports (`docker-compose.yml`) |
  | 10000-19999, 20000-29999 | another project's test harness (kept privately) |
  | 30000 up to the ephemeral range | this project's test servers and e2e stacks (`KARAOKE_TEST_PORT_LOW` moves the start) |

## Container changes run the e2e pipeline

A change to the containers runs the whole pipeline on the compose stack (real servers, real images, audio through the
services), because nothing cheaper can tell whether a container still works. The fast level and an images build
both passed a change that made the service containers read-only and broke separation (numba could no longer write its
cache); only the release check, which runs audio through the real containers, caught it.

- **What counts:** `docker-compose*.yml`, any `*/Dockerfile`, `ops/`, `.env.example` and `tests/e2e/`. The rule lives in
  one place, `container_changed` in `scripts/test-changed-lib.sh`, and `tests/test_test_changed_lib.py` pins it.
- **Locally:** `scripts/test-changed.sh` with no flags runs the e2e section itself when the branch changes those paths,
  so it can't be skipped by accident. `--e2e` adds it for code changes too (CI's full level). `--plan` prints
  `e2e=run` or `e2e=skip`.
- **In CI:** a pull request into `dev` that changes those paths gets the full job (`--images --e2e`) as well as the fast
  level; the fast job asks `scripts/test-changed.sh --plan`, so CI and the script can't disagree. Every other pull
  request into `dev` stays on the fast level, because CI minutes cost money. A draft pull request runs the fast level only.

## The browser tests run under the page policy

The specs in `frontend/e2e/specs` get the Content-Security-Policy from the app itself, so a script, style or socket the
policy forbids is a console error that fails them. `passkeys.mjs` drives a running game with a database (`GAME_URL`, default `http://localhost:8000`)
and adds the policy in `frontend/e2e/csp.txt` (`tests/test_caddyfile.py` keeps it equal to `ops/Caddyfile`) to each
response itself, because Caddy, which sends it in production, is not in front of that game.
The policy forbids eval, so these scripts wait by polling `evaluate` (`frontend/e2e/poll.mjs`), not `waitForFunction`.

```bash
cd frontend && npm run build && node e2e/passkeys.mjs   # with playwright@1.49.1 (PLAYWRIGHT_VERSION) installed
```

## Workflow tests: several browsers against the real stack

`frontend/e2e/specs/*.spec.mjs` are Playwright Test tests against a real compose stack, one test per workflow. The e2e step
of `scripts/test-changed.sh` runs them (`browser_e2e`) after the pipeline tests, on the same stack, in its own compose project
and subnet, with the browsers inside the stack's own network (`E2E_NETWORK`; localhost:5000 is forwarded to karaoke-app,
so the pages keep a secure origin for the microphone, and Chrome never sees other runs' networks come and go); the stack is taken down with `down -v --remove-orphans` and the run fails if any of its containers, volumes or
networks are left (`stack_leftovers`). `@playwright/test` is pinned to `PLAYWRIGHT_VERSION` in `scripts/test-changed-lib.sh`.

The seeded host's one-time code is used once per 30-second step. Every worker records the last step it used in a file
under the OS temp folder (`harness/totp.mjs`), so a worker Playwright restarts after a failure waits for the next step
instead of reusing a spent code.

The fixtures (`frontend/e2e/harness/fixtures.mjs`):

- `open(role, { allow })`: a browser context and page for a `tv` (1920x1080), `phone` or `remote` (mobile, touch) or
  `host` (desktop). Every page fails the test on a console error, an uncaught error, a CSP violation or a 4xx/5xx response,
  unless a regexp in `allow` matches it (`SIGNED_OUT` allows a signed-out page's 401 on `/api/v1/me`). `mic` (notes) gives
  the device a browser whose fake microphone sings those notes, for in-tune and off-key takes.
- `seed.song(title, notes)`: a synthesised song (voice only: a synthesised backing bleeds into the vocal stem) uploaded through the API and processed by the pipeline, once per run per title.
- `seed.account(context)`: a new account, signed in in that context.
- The microphone is Chrome's fake device playing a synthesised tune (`harness/wav.mjs`), never a recording.
- `harness/player.mjs`: `openPlayer(page, song)`, and `sing(page)`, which sings the open song through once and returns
  what the results panel and the live view showed.
- `harness/phone.mjs`: `openPhoneBox(page, song)` opens the player's phone room; `joinPhone(phone, player, joinUrl)` joins it from a phone and starts its microphone; `joinPath(joinUrl)` is the join link's path.
- `harness/queue.mjs`: `queueSong(page, title, singers)` from a remote page, and `clearQueue(request)` as a host.

`specs/your-music.spec.mjs` needs two services of the e2e overlay (`docker-compose.e2e.yml`): `music-stub`
(`tests/e2e/music_stub.py`) writes a music folder of synthesised tracks and answers as LRCLIB, MusicBrainz and the Cover
Art Archive, whose names it holds on the stack's network; `lookup-tls` (`tests/e2e/lookup_tls.sh`) makes its certificate
first. The e2e app trusts only that certificate's CA (`SSL_CERT_FILE`), so no lookup leaves the stack.

A failed test keeps its trace, screenshots and video in `frontend/e2e-results/artifacts`
(`npx playwright show-trace <trace.zip>`). Against a stack you started yourself:

```bash
source scripts/test-changed-lib.sh && E2E_API_URL=http://localhost:8000 KARAOKE_API_KEY=... browser_e2e "$PWD/frontend"
```

## The cycle check

`scripts/check_cycles.py` walks `<base>..HEAD` (the base is `BASE`, else `origin/dev`, else `origin/main`, as
`scripts/test-changed.sh` picks it) and checks that the commits follow test -> feat/fix -> refactor (`AGENTS.md`). It
skips merge commits and `docs:`/`chore:`/`ci:` commits, and prints the commit and the rule for each problem. It runs in the
pre-push hook, in CI for pull requests into `dev`, and by hand:

```bash
python3 scripts/check_cycles.py                      # this branch against the usual base
python3 scripts/check_cycles.py --range A..B         # any range, for example a merged pull request: M^1..M^2
```

A `test:` that corrects the previous test inside a cycle is allowed. Files count as tests by name (`test_*.py`,
`*_test.py`, `*.test.*`, `*.spec.*`) or by an `e2e/` folder. The tests (`tests/test_check_cycles.py`) build synthetic
histories in temp repos with `tests/git_support.py`, which strips the `GIT_*` variables a hook exports.

## The lint hooks by hand

`pre-commit` need not be on `PATH`: run the hooks with `uvx pre-commit run --all-files`.

## Pushing when the checks are slow

git runs the pre-push hook with its connection to GitHub open, and GitHub drops an idle connection, so a hook that runs
for more than a few minutes makes the push fail after the checks passed. Use `scripts/push.sh` (the arguments are
`git push`'s): it runs the checks first, before any connection exists, then pushes with an SSH keepalive. The hook then
finds the tree already passed and returns at once (next section). Plain `git push` still works; for a long run, set the
keepalive once: `git config core.sshCommand "ssh -o ServerAliveInterval=30 -o ServerAliveCountMax=40"`.

## A tree that passed is not checked again

`scripts/test-changed.sh` records each run that passes everything it ran, keyed by the git tree it ran on, under the clone's
common git dir (`.git/karaoke-fullcheck/<tree>`, one line per pass: its mode, commit and time). Every worktree of the clone
sees the record, and the tree, not the commit, is the key: a merge that changes no file is covered too.

- **Mode.** A run's mode is the words of what it adds to the quick checks: `everything` (`TEST_EVERYTHING=1`), `images`
  (`--images`) and `e2e` (`--e2e`), or `quick` for none. A pass covers a run that asks for nothing it did not run: the
  worker's `TEST_EVERYTHING=1 ... --e2e` pass covers the plain pre-push run and `scripts/push.sh`, and the coordinator's
  `TEST_EVERYTHING=1 ... --e2e` review of the same tree. A quick pass never covers a `TEST_EVERYTHING` run.
  A run without `everything` tests only what differs from its base, so its mode also carries `base:<sha>` (the commit
  `origin/dev` or `BASE` named) and its pass covers only the same base: once dev moves, the same tree runs again. An
  `everything` pass covers any base.
- **Skipping.** A covered run runs nothing and prints the pass it found:
  `test-changed: tree <tree> already passed (everything e2e | commit <hash> | <time>); nothing to run for base:<sha>`.
  `TEST_RERUN=1` runs it anyway.
- **What never writes a record.** A failed or interrupted run (the record is the last step), a run with uncommitted or
  untracked changes, and a run whose HEAD moved to another tree while it ran. A record is only ever read for HEAD's own
  tree with a clean working tree, so any edit or new content runs the checks again.

## Test servers leave nothing behind

The throwaway MinIO, Redpanda and Postgres that the tests start (`shared/testing/servers.py`, `karaoke_app/tests/pg.py`,
and `scripts/test-changed.sh` through `test_server` in `scripts/test-changed-lib.sh`) leave no containers or volumes:

- **Data on tmpfs.** Each image declares a `VOLUME` for its data, which docker would fill with an anonymous volume. The
  test servers mount a tmpfs there instead (MinIO's `/data`, Redpanda's `/var/lib/redpanda/data`, Postgres's
  `/var/lib/postgresql`), so test data never reaches the disk and goes with the container.
- **Removed with `-v`.** Teardown runs `docker rm -f -v`, which also takes any anonymous volume.
- **Labelled with their owner.** Every test container carries the label `karaoke-test`. The servers also carry
  `karaoke-test.pid` and `karaoke-test.pidns`: the pytest process or `test-changed.sh` shell that started them, and its
  pid namespace.
- **Reaped when their run dies.** A run killed before its teardown (OOM kill, `kill -9`, a closed session) leaves its
  servers running. The reaper (`shared/testing/reaper.py`) removes, with `-v`, every `karaoke-test` container whose owner
  is dead (judged only when the owner's pid namespace is the reaper's own) or that is older than 12 hours. It runs at the
  start of `scripts/test-changed.sh` and of every pytest session, so the next run cleans up after a killed one. It never
  touches a container without the label (not the game's compose stack) and never removes a volume by itself. Run it by
  hand with `python3 -m shared.testing.reaper [--max-age-hours N]` from the checkout. `make test-services-clean` removes
  every `karaoke-test` container, a running test's included.
- **Run folders too.** The reaper also removes the `karaoke-run.*` folder a killed run left in `$TMPDIR` or `/tmp`, by
  the same rules.
- **npm homes too.** Each node container in `test-changed.sh` gets its own npm home, made under `$TMPDIR` (default
  `/tmp`) as `karaoke-npm-home.<pid>.<pid namespace inode>.<random>` and removed when the container ends. The reaper's
  command line also removes a home left by a killed run, by the same rules, from `$TMPDIR` and `/tmp`. Point `TMPDIR`
  at a folder on disk for a full run when `/tmp` is a small tmpfs or has a per-user quota.
- **A test that must mount a volume labels it**, so the weekly prune can take it if it is left behind:
  `--mount type=volume,dst=/path,volume-label=karaoke-test`.

### The weekly clean-up timer

`ops/systemd/` holds a user service and timer that run the reaper once a week and then
`docker volume prune --force --filter label=karaoke-test`. That prune takes dangling volumes with the label and nothing
else: without `--all` it never prunes a named volume, and it leaves images and the build cache alone. `Persistent=true` runs
a missed week at the next boot. Install it from the checkout the service should run in:

```bash
mkdir -p ~/.config/systemd/user
```

```bash
sed "s|@REPO@|$PWD|" ops/systemd/karaoke-test-cleanup.service > ~/.config/systemd/user/karaoke-test-cleanup.service
```

```bash
cp ops/systemd/karaoke-test-cleanup.timer ~/.config/systemd/user/
```

```bash
systemctl --user daemon-reload && systemctl --user enable --now karaoke-test-cleanup.timer
```

Check it with `systemctl --user list-timers karaoke-test-cleanup.timer`, run it at once with
`systemctl --user start karaoke-test-cleanup.service`, and read what it did with
`journalctl --user -u karaoke-test-cleanup.service`. A user timer only runs while you are logged in unless lingering is on
(`loginctl enable-linger`). To remove it, run `systemctl --user disable --now karaoke-test-cleanup.timer` and delete the
two files.

Volumes that leaked before the test servers moved to tmpfs carry no label, so the prune leaves them. List them with
`docker volume ls -qf dangling=true` and remove the ones you recognise by hand.

## When a run fails and a rerun passes

A test that passes only on a rerun has a cause; find it, never raise a timeout or add a retry. The ones found so far:

- **Redpanda dies at startup: `Could not setup Async I/O ... exceeds the capacity in /proc/sys/fs/aio-max-nr`.** Each
  Redpanda reserves AIO slots from one kernel-wide pool (`fs.aio-max-nr`, 65536 here). A default one takes about 11,000, so
  the live stack, each run's test servers and each e2e stack (several runs at once) use the pool up and the next one
  can't start: the e2e tests then see ECONNREFUSED on the Kafka port, or a publish that hangs. The e2e stack and the test
  servers start Redpanda with `--max-networking-io-control-blocks=1000`, which takes one to about 2,000.
  Check with `cat /proc/sys/fs/aio-nr /proc/sys/fs/aio-max-nr`. A killed run can leave its containers behind (they have the
  label `karaoke-test`; `docker ps --filter label=karaoke-test`), and each Redpanda among them holds its slots until
  it is removed: the next run's reaper does that (see "Test servers leave nothing behind").
- **A run is OOM-killed while several run at once.** In dev-container mode Redpanda sizes its memory from the host's RAM:
  an idle test broker took about 3.6 GiB, so a few runs at once ran the machine short. The test brokers now start with
  `--memory=512M --reserve-memory=0M` (about 100 MiB when idle) in a container capped at 1 GiB
  (`shared/testing/redpanda_options.py`), so a broker that grows anyway is killed alone. Check with
  `docker stats --no-stream $(docker ps -q --filter label=karaoke-test)`.
- **Redpanda log says `full nodes: 1` with the disk nearly empty.** Its partition balancer (status `stalled`,
  `over_disk_limit_nodes`) counts the space partitions may take, not what they hold: ten one-partition topics on the
  512 MiB tmpfs did it with 168 KiB written. It is the balancer's warning, not a refusal (a single node has nowhere to move
  anything, and e2e passed while it was showing), but the e2e stack's `redpanda-data` is 2 GiB so it stays quiet: the tmpfs
  only holds what is written. Watch it with `curl localhost:9644/v1/cluster/partition_balancer/status` inside the container.
- **e2e starts before the broker is reachable.** After `compose up` the e2e section waits for `rpk cluster health` (with the CA, since the admin API is TLS), then for
  the published Kafka port to answer an ApiVersions request (`scripts/kafka_ready.py`), then for the API; if one never
  comes it prints `compose ps -a` and Redpanda's last log lines.
- **Caddy's TLS handshake fails right after start (`TLSV1_ALERT_INTERNAL_ERROR`).** Caddy logs `serving initial
  configuration` about 0.3 s (more under load) before it has issued the certificate for the IP, and answers handshakes in
  between with an alert. `tests/test_caddyfile.py` waits for `certificate obtained successfully` too, then shakes hands once.
- **A test that kills a process on seeing a state file.** The batch runner records an option as running and only then asks
  the server, so a `kill -9` on seeing `running` can land first and leave the server with nothing to finish. The test
  waits until the fake server has recorded the request.
- **A test that compares a shared folder.** `karaoke_app/tests/test_body_limit.py` points `tempfile.tempdir` at its own
  folder and looks only there: other processes write to `/tmp` all the time. Do the same for any test that checks what a
  call left behind.

## Reading the coverage report

Every suite it runs is measured for **line** and **branch** coverage, and the last section prints one line per area:

```
area                    line   branch   baseline line   branch
karaoke_app            95.9%    89.3%           95.9%    89.3%
player                 59.2%    84.4%           59.2%    84.4%
```

- **karaoke_app, notes_service, separation_service:** pytest-cov, with the settings in `[tool.coverage]` of each
  service's `pyproject.toml`. Test code (`tests/`, `test_*.py`, `conftest.py`, `shared/testing/`) isn't counted. The
  real-server tests run in the same pytest session, so they count.
- **player:** `npm run coverage` in `frontend/` (c8 over node's test runner). Every module under `frontend/js` and
  `frontend/services` counts, whether a test loads it or not: one that no test loads shows as 0%, and the gate fails if
  a module is missing from the report altogether. A module that isn't loaded has no known branches, so it adds nothing
  to the **branch** figure until a test loads it. Read the branch figure together with the line figure.
- **root:** every test directly under `tests/` (the gate, the script helpers, the batch runner, the commit hook, the ruff
  and Caddy checks), measured for `scripts/`. It runs when `scripts/` or those tests change, and in CI's fast job too.
  `tests/e2e` (needs the stack), `tests/shared` and `tests/utils` (the shared area) are not part of it.
- Only the areas that ran are reported and gated. `TEST_EVERYTHING=1` reports all of them.

## The baseline

`coverage-baseline.json` holds the committed floor for each area (`line` and `branch`, in percent). The script fails
when an area measures below its floor on either figure, and when an area has no floor. It is a ratchet: the floor only
goes up, towards the 95-100% target.

`tests/test_coverage_gate.py` proves the failure (a drop in line coverage, a drop in branch coverage, an area with no
baseline, a player module missing from the report), and runs in CI's fast job and whenever `scripts/` or `tests/`
change.

## Raising the baseline

A change that adds tests raises the floor in the same PR:

```bash
COVERAGE_UPDATE=1 TEST_EVERYTHING=1 scripts/test-changed.sh
```

Commit the changed `coverage-baseline.json` with the tests that earned it (`chore: raise the coverage baseline`).
`COVERAGE_UPDATE=1` raises areas it measured and never lowers one. Never edit a floor down by hand to get a change
through: add the missing tests instead. A real, justified reduction (for example, deleting a well-tested module) needs a
`test:` or `docs:` commit that says why.

Run it on a quiet machine with all suites: a partial run only updates the areas it ran.

## Capturing a pitch trace (the sung line jumps or drops out)

The player's pitch detector (the AudioWorklet in `frontend/services/pitch-worklet.ts`) records nothing by default.
With `?debug=pitch` it keeps every frame of a run, so the jumps can be diagnosed from evidence instead of guessed at.
The detector runs on the **player** (the laptop's page) even when a phone is the microphone: the phone only sends its
sound over WebRTC. So the trace is switched on in the player's URL, and the phone page needs nothing.

1. Open the player with the flag, for example `https://<laptop>:8443/player.html?debug=pitch` (a song as usual).
2. Turn the microphone on: the laptop's, or the phone's through the QR code. The line under the controls shows the live
   readout (`?debug` alone shows that, without the trace).
3. Press **Play**, sing the song (or the part that goes wrong), then press **Pause** or let the song end. Pausing is the
   stop: the trace is uploaded then, and a **Download pitch trace** link appears with a note saying whether the upload
   worked. Each play-to-pause stretch is its own trace; the ring buffer keeps the last two minutes (12,000 frames).
4. Tell the coordinator, or fetch the traces yourself as a host: in a browser signed in as a host (with the
   authenticator code or a passkey), open these addresses and save the second one as `trace.json`. The API key does
   not open them.

   ```text
   http://localhost:8000/api/v1/debug/pitch-traces                (newest first)
   http://localhost:8000/api/v1/debug/pitch-traces/<trace_id>
   ```

A trace is JSON: `fields` names the columns and every row is one frame, about 100 a second: `t` (ms), `source` (`phone`
or `laptop`), `detector` (`mpm`), `hz` (raw), `clarity`, `rms`, `voiced`, `smoothed_hz` (what the scorer and trail were
given), `shown_midi` (what the trail drew, folded into the target's octave), `target_midi` and `song_time`.

The server keeps traces in its own private bucket (`MINIO_PITCH_TRACES_BUCKET`, default `karaoke-pitch-traces`), takes at
most `PITCH_TRACE_MAX_BYTES` (2 MB) per upload, refuses other sites' pages and signed-out clients, and lets only a host read or delete them (`DELETE` the same URL). It keeps the
newest `PITCH_TRACE_MAX_COUNT` (200) traces from the last `PITCH_TRACE_MAX_AGE_DAYS` (7) days and drops the rest on each upload.
The singer's voice is not in a trace, only the numbers the detector made from it.

**Replaying one in a test.** `replayTrace(trace, smooth)` in `frontend/js/pitch-trace.ts` runs a trace's raw
frequencies through any smoothing function (`createSmoother(5)` from `pitch.ts`, or a new one) and returns the points
plus the number of `jumps` (neighbouring voiced frames more than 6 semitones apart) and `dropouts` (voiced, silent,
voiced again). A fix is tested by replaying a real trace and asserting those counts fall. Don't commit a real trace: it
comes from a person singing. Build a synthetic one (`createTraceBuffer`, as `tests/pitch-trace.test.ts` does).

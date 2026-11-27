# Batch runner

`scripts/batch_runner.py` takes a list of songs through every separation option (`shared/separation_options.py`) one
at a time, through the public API. It keeps its progress in a state file, so it survives a crash or `kill -9` and resumes
at the next unfinished (song, option). It never touches the stack's services directly.

```bash
uv run python -m scripts.batch_runner run --list matches.tsv --state batch-state.json   # from the repo root
uv run python -m scripts.batch_runner status --state batch-state.json
uv run python -m scripts.batch_runner retry  --state batch-state.json
```

## The list

A tab-separated file with the columns `artist`, `title` and `matched_path` (the audio file). `--confidence high` keeps
only rows whose optional `confidence` column says `high`. A song is identified by `source_ref = file:<sha256 of the
file>`, so a song already in the catalog is never ingested twice. Formats the API refuses (anything but mp3, flac, wav,
m4a, ogg) are converted to flac with `ffmpeg`, and the duration comes from `ffprobe` when it is installed.

## What `run` does

For each song, and for each option (`--options fast,high,...`; default all):

1. A new song is ingested with the first option as its `quality`; every later option is requested with
   `POST /api/v1/songs/{id}/reprocess {"quality": option}`. An option the catalog already has stems for
   (`GET /api/v1/songs/{id}/stems`) is marked done without redoing it. The stems of the other options stay, but each
   reprocess makes the option just made the active one (see step 5).
2. It polls `GET /songs/{id}/status` every `--poll` seconds (default 10).
3. **Stuck song.** An attempt still queued or processing after `--timeout` seconds (default 2700) is queued again once
   with `POST /api/v1/songs/{id}/reprocess`. If the second attempt is stuck too, the option is marked `failed` with the
   reason. An attempt that finishes without that option's stems is treated the same way. A song the server reports
   `failed` is marked failed with the server's error and is not queued again.
4. A song the API rejects (a 4xx other than a refused key), or whose file is gone, fails all its options with the
   reason. A server that is away, a refused key or a dropped connection changes nothing: the song stays unfinished,
   and `run` exits 1 so a wrapper can run it again.
5. **Activation, the last step per song.** Once every option of the song is settled, the runner makes one option
   active with `PUT /api/v1/songs/{id}/stems/active {"option": ...}`: the one given by `--activate OPTION`, else the
   song's active option from before the runner first reprocessed it (saved in the state file), else `high`. It does
   nothing when that option is already active, or when the song has no stems for it (a warning says so and the active
   option stays as the last reprocess left it). Activation makes the server queue the notes again, so it comes last
   and is not waited for. It is done once per song: a later run does not undo a change made by hand afterwards.

`--limit N` stops after N songs. The API key comes from `KARAOKE_API_KEY` or `--env-file` (default `.env`);
`--base-url` defaults to `http://localhost:8000`.

## State

`--state` (default `batch-state.json`) holds one record per song (`path`, `ref`, `song_id`, `previous_active`, `activated`) and per option
(`state`: `pending`, `running`, `done` or `failed`; `started`, `requeues`, `reason`). Every change is saved by writing a
temporary file, fsyncing it and renaming it over the old one, so a kill leaves the last complete state. A `running`
option keeps its `started` time, so a restarted runner polls it (and applies the timeout to it) instead of queueing it
again. The one gap: a kill between saving `running` and the API call is recovered by looking the song up by `source_ref`
and its status, so nothing is queued twice. The same save writes `state.txt` beside it: the `status` report.

## `status` and `retry`

`status` prints, per option, how many songs are done, pending (waiting or running) and failed, then each failure's
reason. With `--list` it also counts songs the runner has not reached as pending, and it never writes anything.

```
songs: 3
option  done  pending  failed
fast       2        0       1
high       1        2       0

failed:
  C [fast]: HTTP 422: invalid manifest
```

`retry` puts every failed option back to pending, for the next `run`.

## As a service

`run` makes one pass over the list and exits, so a user service loops it (new rows added to the list are picked up
on the next pass, and finished options are skipped):

```ini
# ~/.config/systemd/user/karaoke-batch.service
[Unit]
Description=Karaoke batch runner (one song at a time)

[Service]
WorkingDirectory=%h/code/JLCodeSource/karaoke-game
ExecStart=/bin/bash -c 'while true; do systemd-inhibit --what=sleep:idle --who=karaoke-batch --why="processing karaoke songs" uv run python -m scripts.batch_runner run --list %h/karaoke-batch/matches.tsv --confidence high --state %h/karaoke-batch/state.json; sleep 1800; done'
Restart=always
RestartSec=60

[Install]
WantedBy=default.target
```

## Tests

`tests/test_batch_*.py` run against `tests/fake_karaoke_api.py`, a fake of the API behaving like the server (also
served over real HTTP for `tests/test_batch_kill.py`, which sends SIGKILL to a real runner process). The audio is
synthesised (`shared/utils/synth_clip.py`). `scripts/test-changed.sh` holds `scripts/batch_runner.py` to 95% line and
branch coverage.

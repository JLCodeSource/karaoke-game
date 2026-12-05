# Third-party notices

This repository is licensed under the [GNU AGPL-3.0](LICENSE). This file lists everything in the repository that is
not our own work, or whose origin needs saying, with its licence and why that licence can sit inside an AGPL-3.0
project. Checked on 2026-12-02 against `dev`.

## Files vendored in the repository

| Path | What | Licence | Compatible with AGPL-3.0? |
|---|---|---|---|
| `frontend/vendor/signalsmith-stretch/SignalsmithStretch.mjs` (and `SignalsmithStretch.d.mts`) | [Signalsmith Stretch](https://signalsmith-audio.co.uk/code/stretch/) 1.3.2, the JS/WebAssembly build from the npm package `signalsmith-stretch`, unmodified. The player uses it as the live pitch shifter for key change. Copyright Geraint Luff / Signalsmith Audio Ltd. | MIT. The full text is in `frontend/vendor/signalsmith-stretch/README.md`, which must stay beside the file. | Yes. MIT is permissive and can be combined with AGPL-3.0 code. The vendored file keeps its own licence; the combined work is AGPL-3.0. |

That is the only third-party code in the repository. There are no vendored fonts (pages use the visitor's
`system-ui` font), no icon sets, no images from elsewhere, no model weights and no sample music. The player's runtime
has no npm dependencies; `frontend/package.json` lists test and build tools only.

## Assets we made

These are our own and are covered by the repository's AGPL-3.0 licence. They are listed because a reader may wonder
where they came from.

| Path | What it is and how it was made |
|---|---|
| `frontend/wake.mp4` | A 2-second, 16 × 16, all-black, silent H.264 video (about 1.5 KB). The phone page plays it, hidden and looping, so a phone browser without the Wake Lock API keeps its screen on. It is synthetic: no source footage. How to regenerate it is below. |
| `frontend/wake.webm` | The same video as `wake.mp4` in VP8 (WebM, about 0.5 KB), for browsers that cannot play H.264. Synthetic, like it. How to regenerate it is below. |
| `docs/img/player-mock.png` | A screenshot of the player's built-in demo mode (`player.html?mock=1`), which plays an invented tune and invented words from `frontend/js/mock.ts`. No real song or lyrics appear. The text is drawn with the screenshotting browser's own system font; no font file is distributed. |
| `frontend/e2e/remote-qr.svg` | A test fixture: the QR code the TV shows for a made-up remote address, rendered by [segno](https://github.com/heuer/segno) (BSD-3-Clause, a dependency of `karaoke_app`). The output of a QR generator isn't covered by the generator's licence. |
| Test audio | Never committed. `shared/utils/synth_clip.py` synthesises the clips the tests use. |

### Regenerating `frontend/wake.mp4`

Needs `ffmpeg` with libx264. Run from the repository root:

```bash
ffmpeg -y -f lavfi -i color=c=black:s=16x16:r=1:d=2 -an -c:v libx264 -pix_fmt yuv420p \
    -movflags +faststart frontend/wake.mp4
```

Check it: `ffprobe -v error -show_entries stream=codec_type,codec_name,width,height,nb_frames -of csv=p=0 frontend/wake.mp4`
prints one `video` stream, `h264`, 16 × 16, 2 frames, and no audio stream. (Run on 2026-12-02, this command produced
a file of the same size, 1571 bytes, with the same stream properties as the committed one.)

### Regenerating `frontend/wake.webm`

Needs `ffmpeg` with libvpx. Run from the repository root:

```bash
ffmpeg -y -f lavfi -i color=c=black:s=16x16:r=1:d=2 -an -c:v libvpx -b:v 8k -auto-alt-ref 0 frontend/wake.webm
```

Check it: `ffprobe -v error -count_frames -show_entries stream=codec_type,codec_name,width,height,nb_read_frames -of csv=p=0 frontend/wake.webm`
prints one stream, `vp8`, `video`, 16 × 16, 2 frames, and no audio stream. (Run on 2026-12-05, it made a file of 561 bytes.)

## Downloaded when you run the game (not in the repository)

The repository ships no model weights. These arrive when the services build or run, and their licences are the
publishers' own:

| What | Where it comes from | Licence |
|---|---|---|
| SwiftF0 pitch model (132 KiB ONNX) | inside the `swift-f0` Python package ([lars76/swift-f0](https://github.com/lars76/swift-f0)), installed by `notes_service` | MIT (as stated by the package) |
| Separation models: `model_bs_roformer_ep_317_sdr_12.9755.ckpt` (the `high` option), the small `fast` MDX-Net model, and the other options listed in `shared/separation_options.py` | downloaded by [audio-separator](https://github.com/nomadkaraoke/python-audio-separator) (MIT) on first use into the separation container's cache | **Each model has its own licence, set by its author, and we have not checked them one by one.** They are never copied into this repository or into our images. Check the licence of a model before you use it for anything beyond your own use, and see the note in the README. |

## Python and npm packages

Packages installed from `uv.lock`, each service's `uv.lock` and `frontend/package-lock.json` keep their own
licences; none is copied into the repository. We use permissively licensed packages (MIT, BSD, Apache-2.0 and similar)
and the dependency audit in [docs/security/dependencies.md](docs/security/dependencies.md) covers known
vulnerabilities, not licences.

## Container images the compose file pulls

These are pulled by Docker when you run the stack. We don't redistribute or modify them, and they run as separate
programs, so their licences don't extend to this repository. We list them so you know what you are running.

| Image | Licence |
|---|---|
| `docker.redpanda.com/redpandadata/redpanda`, `.../console` | Business Source License 1.1 (source-available, free for this kind of use; not open source) |
| `pgsty/silo` (the community fork of MinIO) | AGPL-3.0 |
| `postgres` | PostgreSQL Licence |
| `caddy` | Apache-2.0 |
| `python`, `node` base images | PSF / MIT, plus the Debian packages in them |

If you find something here that is wrong or missing, please open an issue or a pull request.

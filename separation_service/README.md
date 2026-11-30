# separation_service (vocal separation)

Splits a song into vocals and accompaniment. The directory keeps the name of the project's first separator;
the engine is now [audio-separator](https://github.com/nomadkaraoke/python-audio-separator) running ONNX / PyTorch
models: `quality="high"` (default, a BS-RoFormer model, cleaner but slow) or `"fast"` (a small MDX-Net model, the lightest but its vocals are the residual of an instrumental model). Two more
are offered while we compare (the options are rows in `shared/separation_options.py`: model file, overlap, precision;
each run's seconds and peak GPU memory are kept in `SeparationEngine.runs` and logged): `"melband"` (Kim Mel-Band RoFormer) `"bsr368"` (another BS-RoFormer) and `"htdemucs_ft"` (Demucs; its drums, bass and other stems are mixed into the accompaniment) and `"stems6"` (the six-stem Demucs: drums, bass, guitar, piano and other are mixed into the accompaniment and also stored as `{song}_stems6_{name}.mp3` beside it).  `"karaoke"` (the Mel-Roformer karaoke model: the lead voice is the vocals, and the accompaniment keeps the backing vocals and covers).

It consumes `split` commands from the `audio-commands` topic, reads the song from the `karaoke-source` bucket
(`params.source_key`, default `{song_id}.mp3`), writes `{song_id}_{quality}_vocals.mp3` and `{song_id}_{quality}_accompaniment.mp3` (one pair per option, so
several options coexist)
to the `karaoke-vocals` and `karaoke-accompaniment` buckets, emits `separated-events`, and then publishes an
`extract_melody` command for the notes service, with `audio_path` set to the vocals it made. A split whose
option already has stems does nothing (the game server removes them to ask for a redo).

This is the only service that reserves the GPU in `docker-compose.yml` (a 4 GB card is enough). The image comes in
two builds, chosen with the `ACCEL` build argument: `gpu` (CUDA 13 PyTorch and onnxruntime-gpu, about 7 GB; what
Compose builds unless `SEPARATION_ACCEL=cpu`) and `cpu` (the default for a plain `docker build`, and what CI and the
tests use). The two are dependency groups in `pyproject.toml`: `uv sync` installs the CPU one, and
`uv sync --no-group cpu --group gpu` the GPU one. `FORCE_CPU_MODE=true` keeps a GPU build on the CPU. Timings and
the high model's speed settings are in `docs/architecture.md` (GPU budget).

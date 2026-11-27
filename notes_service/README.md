# notes_service (melody notes)

Turns the vocal stem into a list of notes for the piano roll and the scorer. The directory keeps the name of the
service's first engine (Basic Pitch); the pipeline is now SwiftF0 (a 132 KiB ONNX frame-level pitch tracker)
followed by `note_segmenter.py`, and the MIDI file is written with `mido`. See `docs/pitch-pipelines.md` for the
comparison that led to this choice.

It consumes `extract_melody` commands from `audio-commands`, reads the vocals named by the command's `audio_path` (default `{song_id}_vocals.mp3`) from `karaoke-vocals`,
writes `{song_id}.json` (`[{pitch, start, duration}]`, MIDI pitch and seconds) and `{song_id}.mid` to
`karaoke-melody`, and emits `melody-events`.

The model is tiny and runs on the CPU (about 0.13 s per 30 s of audio), so this service does not use the GPU.

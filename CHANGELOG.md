# Release notes

## 0.1.0

First public version.

* Ingest API for song packages (`POST /api/v1/songs`) with API-key authentication; UUID song ids.
* Separation with audio-separator (`high` and `fast` presets) and notes with SwiftF0; only the separator uses the GPU.
* Player with piano roll, timed lyrics, microphone input, live scoring, latency calibration and a results screen.
* Song entry page with upload progress and per-stage status.
* Synthesised test audio; end-to-end tests through the services and through the API.

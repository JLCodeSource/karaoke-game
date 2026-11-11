# Karaoke

An open-source karaoke game you run yourself. Bring your own audio: the game separates the vocals from the
backing track, works out the melody, and lets you sing along against a piano roll and timed lyrics while it scores
your pitch through the microphone.

This repository is under construction; the sections below grow with it.

## Player (demo data)

`frontend/player.html` shows a piano roll of the melody, synced lyrics and audio playback on a shared playhead.
No backend, build step or npm install is needed to try it:

```bash
python3 -m http.server 8000 --directory frontend
# open http://localhost:8000/player.html?mock=1
```

With the backend running, open `/player.html?id=<song id>` (data comes from `GET /songs/{id}`).
If lyrics lack timestamps the UI says so and spreads them evenly.

Tests (containers; no host Node needed):

```bash
docker run --rm -v "$PWD/frontend":/app -w /app node:24-bookworm npm test
```

## Licence

AGPL-3.0, see [LICENSE](LICENSE).

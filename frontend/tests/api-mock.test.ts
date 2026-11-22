import { test } from "node:test";
import assert from "node:assert/strict";
import { normalizeSong, fetchSong } from "../js/api.js";
import { mockRaw } from "../js/mock.js";

test("normalizeSong maps API payload and builds playable urls", () => {
  const s = normalizeSong({
    song_id: "abc", title: "T", artist: "A", audio_url: "minio://x/abc.mp3", vocal_audio_url: "minio://v/abc.mp3",
    melody_notes: [{ pitch: 62, start: 2, duration: 1 }, { pitch: 60, start: 0, duration: 0 }],
    lyrics: [{ text: "hi", start: 0, duration: 1 }],
  });
  assert.equal(s.audioUrl, "/data/accompaniment/abc");
  assert.equal(s.vocalUrl, "/data/vocals/abc");
  assert.deepEqual(s.notes.map((n) => n.start), [0, 2]);
  assert.equal(s.notes[0]?.duration, 0.1);
  assert.equal(s.lyricsTimed, true);
  assert.equal(s.title, "T");
  assert.equal(s.artist, "A");
});
test("normalizeSong accepts lyrics wrapped in an object (stored-document shape)", () => {
  const s = normalizeSong({ song_id: "w", melody_notes: [], lyrics: { lyrics: [{ text: "la", start: 1, duration: 1 }], metadata: {} } });
  assert.equal(s.lyricsTimed, true);
  assert.equal(s.lines[0]?.text, "la");
});
test("mock data is a valid song with timed lyrics aligned to notes", () => {
  const s = normalizeSong(mockRaw());
  assert.ok(s.notes.length > 10);
  assert.equal(s.lyricsTimed, true);
  assert.ok(s.lines.length >= 2);
});
test("fetchSong maps status codes to messages", async () => {
  const mk = (status: number, body: object = {}): typeof fetch => async () => ({ status, ok: status < 400, json: async () => body }) as Response;
  await assert.rejects(fetchSong("x", { fetchImpl: mk(409) }), /still being processed/);
  await assert.rejects(fetchSong("x", { fetchImpl: mk(404) }), /not found/);
  await assert.rejects(fetchSong("x", { fetchImpl: mk(500) }), /500/);
  const s = await fetchSong("x", { fetchImpl: mk(200, { song_id: "x", melody_notes: [], lyrics: [] }) });
  assert.equal(s.id, "x");
});

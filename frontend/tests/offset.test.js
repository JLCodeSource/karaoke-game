import { test } from "node:test";
import assert from "node:assert/strict";
import { LIMIT, clampOffset, formatOffset, loadNudge, lyricTime, saveNudge } from "../js/offset.js";
import { normalizeSong } from "../js/api.js";

function memoryStorage() {
  const data = new Map();
  return { getItem: (k) => (data.has(k) ? data.get(k) : null), setItem: (k, v) => data.set(k, v), removeItem: (k) => data.delete(k), data };
}

test("a positive offset shows lyrics later", () => {
  assert.equal(lyricTime(10, 1.5), 8.5);
  assert.equal(lyricTime(10, -0.5), 10.5);
});

test("offsets are clamped and rounded", () => {
  assert.equal(clampOffset(0.123), 0.12);
  assert.equal(clampOffset(99), LIMIT);
  assert.equal(clampOffset(-99), -LIMIT);
  assert.equal(clampOffset(Number.NaN), 0);
});

test("nudges are remembered per song, and 0 forgets", () => {
  const storage = memoryStorage();
  assert.equal(loadNudge("a", storage), 0);
  saveNudge("a", 0.75, storage);
  saveNudge("b", -0.25, storage);
  assert.equal(loadNudge("a", storage), 0.75);
  assert.equal(loadNudge("b", storage), -0.25);
  saveNudge("a", 0, storage);
  assert.equal(storage.data.has("lyricOffset:a"), false);
});

test("broken or missing storage never throws", () => {
  const broken = { getItem() { throw new Error("denied"); }, setItem() { throw new Error("denied"); }, removeItem() {} };
  assert.equal(loadNudge("a", broken), 0);
  saveNudge("a", 1, broken);
  assert.equal(loadNudge("a", undefined), 0);
  assert.equal(loadNudge("a", { getItem: () => "junk" }), 0);
});

test("format", () => {
  assert.equal(formatOffset(0), "0 s");
  assert.equal(formatOffset(0.25), "+0.25 s");
  assert.equal(formatOffset(-1.5), "-1.5 s");
});

test("the song's own offset comes from the API", () => {
  assert.equal(normalizeSong({ song_id: "x", lyric_offset: -1.2 }).lyricOffset, -1.2);
  assert.equal(normalizeSong({ song_id: "x" }).lyricOffset, 0);
});

test("the player knows when the lyrics were aligned to the vocals", () => {
  assert.equal(normalizeSong({ song_id: "a", lyrics: [], lyrics_aligned: true }).lyricsAligned, true);
  assert.equal(normalizeSong({ song_id: "a", lyrics: [] }).lyricsAligned, false);
});

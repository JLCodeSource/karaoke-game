import { test } from "node:test";
import assert from "node:assert/strict";
import { applyLibrary, debounce, describeSong, libraryParams } from "../js/library.js";
import { listSongs } from "../js/ingest.js";

const songs = [
  { song_id: "1", title: "Paper Lanterns", artist: "The Invented Band", created_at: 3, status: "completed", has_lyrics: true },
  { song_id: "2", title: "Glass Harbour", artist: "The Invented Band", created_at: 1, status: "processing" },
  { song_id: "3", title: "Quiet Orbit", artist: "Night Chöir", created_at: 2, status: "completed", has_lyrics: false },
];
const ids = (list) => list.map((s) => s.song_id);

test("query parameters", () => {
  assert.equal(String(libraryParams({ q: "  lanterns ", sort: "title" })), "q=lanterns&sort=title");
  assert.equal(String(libraryParams({ sort: "loudest" })), "sort=newest");
  assert.equal(String(libraryParams()), "sort=newest");
});

test("filtering matches every word in title or artist, ignoring case and accents", () => {
  assert.deepEqual(ids(applyLibrary(songs, { q: "invented harbour" })), ["2"]);
  assert.deepEqual(ids(applyLibrary(songs, { q: "CHOIR" })), ["3"]);
  assert.deepEqual(ids(applyLibrary(songs, { q: "nothing like it" })), []);
});

test("sorting", () => {
  assert.deepEqual(ids(applyLibrary(songs, {})), ["1", "3", "2"]); // newest first
  assert.deepEqual(ids(applyLibrary(songs, { sort: "title" })), ["2", "1", "3"]);
  assert.deepEqual(ids(applyLibrary(songs, { sort: "artist" })), ["3", "2", "1"]);
});

test("each row's label, badges and whether it can be played", () => {
  assert.deepEqual(describeSong(songs[0]), { label: "Paper Lanterns - The Invented Band", playable: true, badges: ["lyrics"] });
  assert.deepEqual(describeSong(songs[1]), { label: "Glass Harbour - The Invented Band", playable: false, badges: ["being prepared"] });
  assert.deepEqual(describeSong({ title: "Solo", status: "completed" }).badges, []); // older server: no lyrics info
  assert.equal(describeSong({ title: "X", status: "failed" }).badges[0], "failed");
});

test("debounce runs once after the last call", () => {
  const timers = [];
  const calls = [];
  const run = debounce((v) => calls.push(v), 250, {
    setTimer: (fn) => (timers.push(fn), timers.length),
    clearTimer: (id) => (timers[id - 1] = null),
  });
  run("a");
  run("ab");
  timers.filter(Boolean).forEach((fn) => fn());
  assert.deepEqual(calls, ["ab"]);
});

test("listSongs passes the library parameters", async () => {
  let asked = "";
  await listSongs({ params: libraryParams({ q: "x" }), fetchImpl: async (url) => ((asked = url), { ok: true, json: async () => [] }) });
  assert.equal(asked, "/api/v1/songs?q=x&sort=newest");
  await listSongs({ fetchImpl: async (url) => ((asked = url), { ok: true, json: async () => [] }) });
  assert.equal(asked, "/api/v1/songs");
});

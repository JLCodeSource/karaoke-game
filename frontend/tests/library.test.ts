import { test } from "node:test";
import assert from "node:assert/strict";
import { applyLibrary, coverUrl, debounce, describeSong, libraryParams, type SongSummary } from "../js/library.js";
import { listSongs } from "../js/ingest.js";
import { fetchStub, reply } from "./helpers.ts";

const songs = [
  { song_id: "1", title: "Paper Lanterns", artist: "The Invented Band", created_at: 3, status: "completed", has_lyrics: true },
  { song_id: "2", title: "Glass Harbour", artist: "The Invented Band", created_at: 1, status: "processing" },
  { song_id: "3", title: "Quiet Orbit", artist: "Night Chöir", created_at: 2, status: "completed", has_lyrics: false },
];
const ids = (list: { song_id: string }[]): string[] => list.map((s) => s.song_id);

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
  assert.deepEqual(describeSong(songs[0] as SongSummary), { label: "Paper Lanterns - The Invented Band", playable: true, badges: ["lyrics"] });
  assert.deepEqual(describeSong(songs[1] as SongSummary), { label: "Glass Harbour - The Invented Band", playable: false, badges: ["being prepared"] });
  assert.deepEqual(describeSong({ song_id: "s", title: "Solo", status: "completed" }).badges, []); // older server: no lyrics info
  assert.equal(describeSong({ song_id: "x", title: "X", status: "failed" }).badges[0], "failed");
});

test("debounce runs once after the last call", () => {
  const timers: (null | (() => void))[] = [];
  const calls: string[] = [];
  const run = debounce((v: string) => void calls.push(v), 250, {
    setTimer: ((fn: () => void) => (timers.push(fn), timers.length)) as unknown as typeof setTimeout,
    clearTimer: ((id: number) => void (timers[id - 1] = null)) as unknown as typeof clearTimeout,
  });
  run("a");
  run("ab");
  timers.forEach((fn) => fn?.());
  assert.deepEqual(calls, ["ab"]);
});

test("listSongs passes the library parameters", async () => {
  let asked = "";
  await listSongs({ params: libraryParams({ q: "x" }), fetchImpl: fetchStub((url) => ((asked = url), reply([]))) });
  assert.equal(asked, "/api/v1/songs?q=x&sort=newest");
  await listSongs({ fetchImpl: fetchStub((url) => ((asked = url), reply([]))) });
  assert.equal(asked, "/api/v1/songs");
});

test("a song with cover art has a cover URL, with the id encoded", () => {
  assert.equal(coverUrl({ song_id: "1", title: "Paper Lanterns", has_cover: true }), "/api/v1/songs/1/cover");
  assert.equal(coverUrl({ song_id: "a b/c", title: "X", has_cover: true }, "http://game"), "http://game/api/v1/songs/a%20b%2Fc/cover");
});

test("no cover URL when the song has none or the server does not say", () => {
  assert.equal(coverUrl({ song_id: "1", title: "X", has_cover: false }), null);
  assert.equal(coverUrl({ song_id: "1", title: "X" }), null);
  assert.equal(coverUrl({ song_id: "1", title: "X", has_cover: null }), null);
});

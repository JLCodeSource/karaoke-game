import { test } from "node:test";
import assert from "node:assert/strict";
import { fetchStub, reply } from "./helpers.ts";
import { artUrl, describeFile, enrichFile, formatDuration, foundLyricsLabel, listMusic, lyricsLabel, needsLookup } from "../js/music.js";

test("durations", () => {
  assert.equal(formatDuration(187.4), "3:07");
  assert.equal(formatDuration(59.6), "1:00");
  assert.equal(formatDuration(null), "");
  assert.equal(formatDuration(0), "");
});

test("lyrics in words", () => {
  assert.equal(lyricsLabel({ lyrics: null }), "No lyrics");
  assert.equal(lyricsLabel({ lyrics: "synced", lyrics_from: "lrc file" }), "Timed lyrics (lrc file)");
  assert.equal(lyricsLabel({ lyrics: "plain", lyrics_from: "embedded" }), "Lyrics, not timed (embedded)");
});

test("cover art URL only when there is art, with the path encoded", () => {
  assert.equal(artUrl({ path: "A & B/01 #1.flac", art_from: "folder" }), "/api/v1/music/art?path=A%20%26%20B%2F01%20%231.flac");
  assert.equal(artUrl({ path: "x.wav", art_from: null }), null);
});

test("describing a file", () => {
  assert.equal(describeFile({ artist: "Night Choir", title: "Quiet Orbit" }), "Night Choir - Quiet Orbit");
  assert.equal(describeFile({ artist: null, title: "Quiet Orbit" }), "Quiet Orbit");
});

test("listing asks the API with the search words", async () => {
  const urls: string[] = [];
  const fetchImpl = fetchStub((url) => (urls.push(url), reply({ configured: true, total: 0, files: [] })));
  await listMusic("  night choir ", { fetchImpl });
  await listMusic("", { fetchImpl });
  assert.deepEqual(urls, ["/api/v1/music?q=night+choir", "/api/v1/music"]);
  await assert.rejects(listMusic("", { fetchImpl: fetchStub(() => reply({}, { status: 500 })) }), /500/);
});

test("what is worth looking up", () => {
  assert.equal(needsLookup({ lyrics: "synced", art_from: "embedded" }), false);
  assert.equal(needsLookup({ lyrics: "plain", art_from: "folder" }), true);
  assert.equal(needsLookup({ lyrics: "synced", art_from: null }), true);
});

test("what a lookup found, in words", () => {
  assert.equal(foundLyricsLabel({ lyrics: null, looked_for: [] }), null);
  assert.equal(foundLyricsLabel({ lyrics: { kind: "synced", fit: "synced", source: "LRCLIB", lines: 31, preview: [] }, looked_for: [] }), "Timed lyrics found (LRCLIB, 31 lines)");
  assert.equal(
    foundLyricsLabel({ lyrics: { kind: "synced", fit: "approx", source: "LRCLIB", lines: 2, preview: [] }, looked_for: [] }),
    "Timed lyrics found (LRCLIB, 2 lines) - timing may be a little off",
  );
});

test("a lookup that found word timing says so", () => {
  const lyrics = { kind: "synced", fit: "synced", source: "LRCLIB", lines: 31, preview: [], has_word_sync: true };
  assert.equal(foundLyricsLabel({ lyrics, looked_for: [] }), "Timed lyrics found (LRCLIB, 31 lines, with word timing)");
  assert.equal(
    foundLyricsLabel({ lyrics: { ...lyrics, fit: "approx" }, looked_for: [] }),
    "Timed lyrics found (LRCLIB, 31 lines, with word timing) - timing may be a little off",
  );
  assert.equal(foundLyricsLabel({ lyrics: { ...lyrics, has_word_sync: false }, looked_for: [] }), "Timed lyrics found (LRCLIB, 31 lines)");
});

test("enrich posts the path and passes the server's refusal on", async () => {
  const calls: unknown[] = [];
  const ok = fetchStub((url, init) => (calls.push([url, init?.method, JSON.parse(String(init?.body))]), reply({ path: "a.wav" })));
  assert.deepEqual(await enrichFile("a.wav", { fetchImpl: ok }), { path: "a.wav" });
  assert.deepEqual(calls, [["/api/v1/music/enrich", "POST", { path: "a.wav" }]]);
  const off = fetchStub(() => reply({ detail: "Online lookups are switched off (ENRICH_ONLINE=0)" }, { status: 503 }));
  await assert.rejects(enrichFile("a.wav", { fetchImpl: off }), /switched off/);
});

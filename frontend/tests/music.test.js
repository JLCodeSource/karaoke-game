import { test } from "node:test";
import assert from "node:assert/strict";
import { artUrl, describeFile, formatDuration, listMusic, lyricsLabel } from "../js/music.js";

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
  const urls = [];
  const fetchImpl = async (url) => (urls.push(url), { ok: true, json: async () => ({ configured: true, total: 0, files: [] }) });
  await listMusic("  night choir ", { fetchImpl });
  await listMusic("", { fetchImpl });
  assert.deepEqual(urls, ["/api/v1/music?q=night+choir", "/api/v1/music"]);
  await assert.rejects(listMusic("", { fetchImpl: async () => ({ ok: false, status: 500 }) }), /500/);
});

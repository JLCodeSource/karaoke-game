import { test } from "node:test";
import assert from "node:assert/strict";
import { fetchStub, reply } from "./helpers.ts";
import { artUrl, describeFile, enrichFile, formatDuration, foundLyricsLabel, importLabel, importSongs, importSummary, KeyRefusedError, listMusic, lyricsLabel, needsLookup } from "../js/music.js";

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

test("import posts the chosen paths and returns one result each", async () => {
  const calls: unknown[] = [];
  const results = [
    { path: "a.wav", status: "imported", song_id: "s1", reason: null },
    { path: "b.wav", status: "already_there", song_id: "s0", reason: null },
  ];
  const ok = fetchStub((url, init) => (calls.push([url, init?.method, JSON.parse(String(init?.body))]), reply({ results })));
  assert.deepEqual(await importSongs(["a.wav", "b.wav"], { apiKey: "k", fetchImpl: ok }), results);
  assert.deepEqual(calls, [["/api/v1/music/import", "POST", { paths: ["a.wav", "b.wav"] }]]);
});

test("import passes the server's refusal on, and says so when it gives none", async () => {
  const refused = fetchStub(() => reply({ detail: "the song catalog is not configured" }, { status: 503 }));
  await assert.rejects(importSongs(["a.wav"], { apiKey: "k", fetchImpl: refused }), /catalog is not configured/);
  await assert.rejects(importSongs(["a.wav"], { apiKey: "k", fetchImpl: fetchStub(() => new Response("", { status: 502 })) }), /Import failed \(502\)/);
});

test("each result in words", () => {
  assert.equal(importLabel({ path: "a.wav", status: "imported", song_id: "s1" }), "Imported: getting it ready to sing");
  assert.equal(importLabel({ path: "a.wav", status: "already_there", song_id: "s1" }), "Already in your library");
  assert.equal(importLabel({ path: "a.wav", status: "failed", reason: "Not readable audio" }), "Failed: Not readable audio");
  assert.equal(importLabel({ path: "a.wav", status: "failed" }), "Failed");
});

test("the outcome of a run in one line", () => {
  const result = (status: "imported" | "already_there" | "failed") => ({ path: "x", status });
  assert.equal(importSummary([result("imported"), result("imported"), result("already_there"), result("failed")]), "2 imported, 1 already there, 1 failed");
  assert.equal(importSummary([result("imported")]), "1 imported");
  assert.equal(importSummary([]), "Nothing imported");
});

/** A server that imports nothing and notes the key header of each request (null when there is none). */
function keyRecorder(): { keys: (string | null)[]; fetchImpl: typeof fetch } {
  const keys: (string | null)[] = [];
  return { keys, fetchImpl: fetchStub((_url, init) => (keys.push(new Headers(init?.headers).get("X-API-Key")), reply({ results: [] }))) };
}

test("an import sends the API key, trimmed, in the header an upload uses", async () => {
  const { keys, fetchImpl } = keyRecorder();
  await importSongs(["a.wav"], { apiKey: "  secret  ", fetchImpl });
  assert.deepEqual(keys, ["secret"]);
});

test("without a key nothing is sent, and the error says what to do", async () => {
  let sent = 0;
  const fetchImpl = fetchStub(() => (sent++, reply({ results: [] })));
  for (const apiKey of [undefined, "", "   "]) {
    await assert.rejects(importSongs(["a.wav"], { apiKey, fetchImpl }), (err: unknown) => err instanceof KeyRefusedError && /Enter the game's API key/.test(err.message));
  }
  assert.equal(sent, 0);
});

test("a signed-in host imports without a key: the request goes on the session, with no key header", async () => {
  const { keys, fetchImpl } = keyRecorder();
  await importSongs(["a.wav"], { apiKey: "  ", host: true, fetchImpl });
  assert.deepEqual(keys, [null]);
});

test("a host session the server refuses says to sign in again or enter the key", async () => {
  const refused = fetchStub(() => reply({ detail: "Sign in as a host, or send the API key" }, { status: 401 }));
  await assert.rejects(importSongs(["a.wav"], { host: true, fetchImpl: refused }), (err: unknown) => err instanceof KeyRefusedError && err.message === "Sign in again as a host, or enter the game's API key.");
});

test("a key the server refuses is a KeyRefusedError that says so", async () => {
  const refused = fetchStub(() => reply({ detail: "Missing or invalid API key" }, { status: 401 }));
  await assert.rejects(importSongs(["a.wav"], { apiKey: "wrong", fetchImpl: refused }), (err: unknown) => err instanceof KeyRefusedError && err.message === "That API key was not accepted.");
});

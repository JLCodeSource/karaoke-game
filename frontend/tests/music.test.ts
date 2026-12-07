import { test } from "node:test";
import assert from "node:assert/strict";
import { fetchStub, reply } from "./helpers.ts";
import {
  addFolder,
  artUrl,
  browseFolders,
  describeFile,
  enrichFile,
  folderLabel,
  formatDuration,
  foundLyricsLabel,
  importLabel,
  importSongs,
  importSummary,
  KeyRefusedError,
  listFolders,
  lookupLyrics,
  runLookup,
  type LookupBatch,
  type LookupTotals,
  listMusic,
  lyricsLabel,
  needsLookup,
  removeFolder,
  scanLabel,
  scanStatus,
  startScan,
  type MusicFolder,
  type ScanJob,
} from "../js/music.js";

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

test("listing asks the indexed files, a page of 200, with the search words", async () => {
  const urls: string[] = [];
  const fetchImpl = fetchStub((url) => (urls.push(url), reply({ configured: true, total: 0, files: [] })));
  await listMusic("  night choir ", { fetchImpl });
  await listMusic("", { fetchImpl });
  assert.deepEqual(urls, ["/api/v1/music/files?q=night+choir&page_size=200", "/api/v1/music/files?page_size=200"]);
  await assert.rejects(listMusic("", { fetchImpl: fetchStub(() => reply({}, { status: 500 })) }), /500/);
});

test("a listed file is named by its path in the music root, which the art and lookup routes take", async () => {
  const file = { file_id: 7, path: "a.wav", root_path: "Jazz/a.wav", title: "A", lyrics: "synced", lyrics_source: "embedded", art_from: null };
  const fetchImpl = fetchStub(() => reply({ configured: true, total: 1, files: [file] }));
  const [found] = (await listMusic("", { fetchImpl })).files;
  assert.deepEqual([found?.file_id, found?.path, found?.lyrics_from], [7, "Jazz/a.wav", "embedded"]);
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

test("import posts the chosen files' ids and returns one result each", async () => {
  const calls: unknown[] = [];
  const results = [
    { file_id: 1, path: "a.wav", status: "imported", song_id: "s1", reason: null },
    { file_id: 2, path: "b.wav", status: "already_there", song_id: "s0", reason: null },
  ];
  const ok = fetchStub((url, init) => (calls.push([url, init?.method, JSON.parse(String(init?.body))]), reply({ results })));
  assert.deepEqual(await importSongs([1, 2], { apiKey: "k", fetchImpl: ok }), results);
  assert.deepEqual(calls, [["/api/v1/music/files/import", "POST", { ids: [1, 2] }]]);
});

test("import passes the server's refusal on, and says so when it gives none", async () => {
  const refused = fetchStub(() => reply({ detail: "the song catalog is not configured" }, { status: 503 }));
  await assert.rejects(importSongs([1], { apiKey: "k", fetchImpl: refused }), /catalog is not configured/);
  await assert.rejects(importSongs([1], { apiKey: "k", fetchImpl: fetchStub(() => new Response("", { status: 502 })) }), /Import failed \(502\)/);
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
  await importSongs([1], { apiKey: "  secret  ", fetchImpl });
  assert.deepEqual(keys, ["secret"]);
});

test("without a key nothing is sent, and the error says what to do", async () => {
  let sent = 0;
  const fetchImpl = fetchStub(() => (sent++, reply({ results: [] })));
  for (const apiKey of [undefined, "", "   "]) {
    await assert.rejects(importSongs([1], { apiKey, fetchImpl }), (err: unknown) => err instanceof KeyRefusedError && /Enter the game's API key/.test(err.message));
  }
  assert.equal(sent, 0);
});

test("a signed-in host imports without a key: the request goes on the session, with no key header", async () => {
  const { keys, fetchImpl } = keyRecorder();
  await importSongs([1], { apiKey: "  ", host: true, fetchImpl });
  assert.deepEqual(keys, [null]);
});

test("a host session the server refuses says to sign in again or enter the key", async () => {
  const refused = fetchStub(() => reply({ detail: "Sign in as a host, or send the API key" }, { status: 401 }));
  await assert.rejects(importSongs([1], { host: true, fetchImpl: refused }), (err: unknown) => err instanceof KeyRefusedError && err.message === "Sign in again as a host, or enter the game's API key.");
});

test("a key the server refuses is a KeyRefusedError that says so", async () => {
  const refused = fetchStub(() => reply({ detail: "Missing or invalid API key" }, { status: 401 }));
  await assert.rejects(importSongs([1], { apiKey: "wrong", fetchImpl: refused }), (err: unknown) => err instanceof KeyRefusedError && err.message === "That API key was not accepted.");
});

const folder = (over: Partial<MusicFolder> = {}): MusicFolder => ({
  folder_id: 1,
  path: "Jazz",
  label: "Jazz",
  added_by: "Ann",
  created_at: "2026-12-06T10:00:00+00:00",
  last_scan_at: null,
  scan_status: "never",
  file_count: 0,
  ...over,
});
const job = (over: Partial<ScanJob> = {}): ScanJob => ({
  job_id: "j1",
  state: "running",
  total: 40,
  processed: 12,
  counts: { added: 0, updated: 0, unchanged: 0, removed: 0 },
  ...over,
});

/** What each call of a recording fetch was: [url, method, body]. */
function recorder(answer: Response | (() => Response)): { calls: unknown[]; fetchImpl: typeof fetch } {
  const calls: unknown[] = [];
  const fetchImpl = fetchStub((url, init) => (calls.push([url, init?.method ?? "GET", init?.body ? JSON.parse(String(init.body)) : undefined]), typeof answer === "function" ? answer() : answer));
  return { calls, fetchImpl };
}

test("the folder list is read from the API", async () => {
  const { calls, fetchImpl } = recorder(reply({ configured: true, folders: [folder()] }));
  assert.deepEqual((await listFolders({ fetchImpl })).folders.map((f) => f.path), ["Jazz"]);
  assert.deepEqual(calls, [["/api/v1/music/folders", "GET", undefined]]);
  await assert.rejects(listFolders({ fetchImpl: fetchStub(() => reply({}, { status: 500 })) }), /500/);
});

test("browsing asks for the subfolders of a path, encoded", async () => {
  const listing = { path: "A & B", parent: ".", folders: [{ name: "x", path: "A & B/x" }] };
  const { calls, fetchImpl } = recorder(reply(listing));
  assert.deepEqual(await browseFolders("A & B", { fetchImpl }), listing);
  assert.deepEqual(await browseFolders(undefined, { fetchImpl }), listing);
  assert.deepEqual(calls, [["/api/v1/music/browse?path=A+%26+B", "GET", undefined], ["/api/v1/music/browse", "GET", undefined]]);
  await assert.rejects(browseFolders("..", { fetchImpl: fetchStub(() => reply({ detail: "Not a path inside the music folder" }, { status: 400 })) }), /Not a path inside/);
});

test("adding and removing a folder", async () => {
  const added = recorder(reply(folder(), { status: 201 }));
  assert.equal((await addFolder("Jazz", "Jazz night", { fetchImpl: added.fetchImpl })).path, "Jazz");
  await addFolder("Rock", undefined, { fetchImpl: added.fetchImpl });
  assert.deepEqual(added.calls, [["/api/v1/music/folders", "POST", { path: "Jazz", label: "Jazz night" }], ["/api/v1/music/folders", "POST", { path: "Rock" }]]);
  await assert.rejects(addFolder("Jazz", undefined, { fetchImpl: fetchStub(() => reply({ detail: "That folder is already in the list" }, { status: 409 })) }), /already in the list/);

  const removed = recorder(new Response(null, { status: 204 }));
  await removeFolder(3, { fetchImpl: removed.fetchImpl });
  assert.deepEqual(removed.calls, [["/api/v1/music/folders/3", "DELETE", undefined]]);
  await assert.rejects(removeFolder(3, { fetchImpl: fetchStub(() => reply({}, { status: 404 })) }), /404/);
});

test("a scan starts for one folder or all, and its progress is polled by job id", async () => {
  const started = recorder(reply(job(), { status: 202 }));
  assert.equal((await startScan(undefined, { fetchImpl: started.fetchImpl })).job_id, "j1");
  await startScan(3, { fetchImpl: started.fetchImpl });
  assert.deepEqual(started.calls, [["/api/v1/music/scan", "POST", {}], ["/api/v1/music/scan", "POST", { folder_id: 3 }]]);
  const polled = recorder(reply(job({ state: "done" })));
  assert.equal((await scanStatus("j 1", { fetchImpl: polled.fetchImpl })).state, "done");
  assert.deepEqual(polled.calls, [["/api/v1/music/scan/j%201", "GET", undefined]]);
});

test("a scan that is already running is reported as that job, not as a failure", async () => {
  const running = recorder(reply({ detail: "a scan is already running", ...job() }, { status: 409 }));
  assert.equal((await startScan(undefined, { fetchImpl: running.fetchImpl })).job_id, "j1");
});

test("a scan in words: progress, result, failure", () => {
  assert.equal(scanLabel(job()), "Scanning: 12 of 40 files…");
  assert.equal(scanLabel(job({ total: 0, processed: 0 })), "Scanning…");
  assert.equal(scanLabel(job({ state: "done", counts: { added: 3, updated: 1, unchanged: 30, removed: 2 } })), "Scan finished: 3 new, 1 changed, 2 gone, 30 unchanged");
  assert.equal(scanLabel(job({ state: "done", counts: { added: 0, updated: 0, unchanged: 5, removed: 0 } })), "Scan finished: nothing new, 5 unchanged");
  assert.equal(scanLabel(job({ state: "failed", error: "The job failed; the server log says why" })), "Scan failed: The job failed; the server log says why");
});

test("a folder in words: where it is, how many files and when it was scanned", () => {
  assert.equal(folderLabel(folder()), "Jazz: not scanned yet");
  assert.equal(folderLabel(folder({ scan_status: "scanning" })), "Jazz: scanning…");
  assert.equal(folderLabel(folder({ scan_status: "done", file_count: 1 })), "Jazz: 1 file");
  assert.equal(folderLabel(folder({ scan_status: "done", file_count: 12 })), "Jazz: 12 files");
  assert.equal(folderLabel(folder({ scan_status: "failed", file_count: 12 })), "Jazz: the last scan failed (12 files from before)");
  assert.equal(folderLabel(folder({ path: ".", label: "Music", scan_status: "done", file_count: 2 })), "Music: 2 files");
});

const batches = (...replies: Array<LookupBatch | Error>) => {
  const queue = [...replies];
  return async (): Promise<LookupBatch> => {
    const next = queue.shift();
    if (!next) throw new Error("asked for more batches than expected");
    if (next instanceof Error) throw next;
    return next;
  };
};

test("a lookup run asks batch after batch until nothing remains, adding up the totals", async () => {
  const seen: LookupTotals[] = [];
  const run = await runLookup(batches({ checked: 20, found: 5, remaining: 30 }, { checked: 20, found: 8, remaining: 10 }, { checked: 10, found: 1, remaining: 0 }), {
    onProgress: (totals) => seen.push(totals),
  });
  assert.deepEqual(run, { checked: 50, found: 14, failed: 0, remaining: 0, ended: "done" });
  assert.deepEqual(seen.map((t) => [t.checked, t.found, t.remaining]), [[20, 5, 30], [40, 13, 10], [50, 14, 0]]);
});

test("pressing Stop ends the run after the batch in flight", async () => {
  let stop = false;
  const run = await runLookup(batches({ checked: 20, found: 2, remaining: 40 }), {
    stopped: () => stop,
    onProgress: () => {
      stop = true;
    },
  });
  assert.deepEqual(run, { checked: 20, found: 2, failed: 0, remaining: 40, ended: "stopped" });
});

test("a run keeps count of failed files and stops when a batch failed and found nothing", async () => {
  const ok = await runLookup(batches({ checked: 20, found: 3, failed: 2, remaining: 10 }, { checked: 10, found: 1, failed: 0, remaining: 0 }));
  assert.deepEqual(ok, { checked: 30, found: 4, failed: 2, remaining: 0, ended: "done" });
  const bad = await runLookup(batches({ checked: 20, found: 3, remaining: 30 }, { checked: 20, found: 0, failed: 20, remaining: 10 }));
  assert.deepEqual(bad, { checked: 40, found: 3, failed: 20, remaining: 10, ended: "failures" });
});

test("a run stops when a batch checks nothing, so it cannot loop for ever", async () => {
  const run = await runLookup(batches({ checked: 0, found: 0, remaining: 5 }));
  assert.equal(run.ended, "stalled");
});

test("lookupLyrics posts the folder and limit, and passes the server's refusal on (the lookup is switched off)", async () => {
  const calls: unknown[] = [];
  const ok = fetchStub((url, init) => (calls.push([url, init?.method, JSON.parse(String(init?.body))]), reply({ checked: 1, found: 1, remaining: 0 })));
  assert.deepEqual(await lookupLyrics({ folderId: 3, limit: 20 }, { host: true, fetchImpl: ok }), { checked: 1, found: 1, remaining: 0 });
  assert.deepEqual(calls, [["/api/v1/music/lookup", "POST", { folder_id: 3, limit: 20 }]]);
  await lookupLyrics({}, { host: true, fetchImpl: ok });
  assert.deepEqual(calls[1], ["/api/v1/music/lookup", "POST", {}]);
  const off = fetchStub(() => reply({ detail: "Online lookups are switched off (ENRICH_ONLINE=0)" }, { status: 503 }));
  await assert.rejects(lookupLyrics({}, { host: true, fetchImpl: off }), /switched off/);
});

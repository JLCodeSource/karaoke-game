import { test } from "node:test";
import assert from "node:assert/strict";
import { installPage, manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { readFileSync } from "node:fs";
import { memoryStorage, must, reply } from "./helpers.ts";

const page = installPage(["filter", "find-all", "status", "not-set", "music-table", "music-rows", "import-selected", "select-all", "import-key"], {
  "find-all": "button",
  filter: "input",
  "import-selected": "button",
  "select-all": "input",
  "import-key": "input",
});
const session = memoryStorage({ apiKey: "remembered-key" }); // the player keeps the key here
setGlobal("sessionStorage", session);

// the filter waits 250 ms after the last keystroke: run that wait by hand
const timers = manualTimers();
const runTimers = () => timers.run();

const files = [
  { path: "a/one.mp3", title: "One", artist: "Ann", lyrics: "synced", lyrics_from: "tag", art_from: "tag", album: "Album", duration: 187.4 },
  { path: "b/two.mp3", title: "Two", lyrics: "plain" },
  { path: "c/three.mp3", title: "Three", art_from: "folder" },
];
let calls: { url: string; init?: RequestInit }[] = [];
let handler: (url: string, init?: RequestInit) => Response | Promise<Response> = () => reply({ configured: true, total: 3, files });
setGlobal("fetch", async (url: string, init?: RequestInit) => {
  calls.push({ url, init });
  return handler(url, init);
});

await import("../js/music-page.js");
await settle(3);
const keyAtLoad = page.el("import-key").value; // before any test types in the field

const rows = () => page.el("music-rows").children;
const cell = (row: number, col: number) => rows()[row]?.children[col];

test("the folder's files fill the table with cover, name, length, lyrics state and a lookup button where something is missing", () => {
  assert.equal(calls[0]?.url, "/api/v1/music");
  assert.equal(page.el("status").textContent, "3 files");
  assert.equal(page.el("not-set").hidden, true);
  assert.equal(page.el("music-table").hidden, false);
  assert.equal(page.el("find-all").hidden, false);
  assert.equal(rows().length, 3);
  assert.equal(cell(0, 0)?.children[0]?.src, "/api/v1/music/art?path=a%2Fone.mp3");
  assert.equal(cell(0, 0)?.children[0]?.loading, "lazy");
  assert.equal(cell(0, 1)?.children[0]?.textContent, "Ann - One");
  assert.equal(cell(0, 1)?.children[1]?.textContent, "Album · a/one.mp3");
  assert.equal(cell(0, 2)?.textContent, "3:07");
  assert.equal(cell(0, 3)?.textContent, "Timed lyrics (tag)");
  assert.equal(cell(0, 3)?.className, "good");
  assert.equal(rows()[0]?.dataset.lookup, undefined); // timed lyrics and a cover: nothing to find
  assert.equal(cell(0, 4)?.children.length, 0);
  assert.equal(cell(1, 1)?.children[0]?.textContent, "Two");
  assert.equal(cell(1, 1)?.children[1]?.textContent, "b/two.mp3");
  assert.equal(cell(1, 0)?.children.length, 0);
  assert.equal(cell(1, 3)?.className, "some");
  assert.equal(cell(2, 3)?.textContent, "No lyrics");
  assert.equal(cell(2, 3)?.className, "none");
  assert.equal(cell(1, 4)?.children[0]?.title, "Look for timed lyrics and cover art online");
  assert.equal(cell(2, 4)?.children[0]?.title, "Look for timed lyrics online");
  assert.equal(rows()[1]?.dataset.lookup, "1");
});

test("Find missing asks the server, shows the lyrics and cover that came back, and says Found", async () => {
  handler = () => reply({ looked_for: ["lyrics", "art"], lyrics: { kind: "synced", source: "lrclib", lines: 12, fit: "synced", preview: ["la", "la"] }, art: { url: "/c.jpg", source: "caa" } });
  const button = cell(1, 4)?.children[0];
  await button?.fire("click");
  await settle(3);
  const post = calls.at(-1);
  assert.equal(post?.url, "/api/v1/music/enrich");
  assert.equal(post?.init?.body, JSON.stringify({ path: "b/two.mp3" }));
  assert.equal(cell(1, 3)?.textContent, "Timed lyrics found (lrclib, 12 lines)");
  assert.equal(cell(1, 3)?.className, "found");
  assert.equal(cell(1, 3)?.title, "la / la");
  assert.equal(cell(1, 0)?.children[0]?.src, "/c.jpg");
  assert.equal(cell(1, 0)?.children[0]?.title, "Cover from caa");
  assert.equal(cell(1, 0)?.classList.contains("found"), true);
  assert.equal(cell(1, 4)?.textContent, "Found");
  assert.equal(cell(1, 4)?.className, "found");
  assert.equal(rows()[1]?.dataset.lookup, undefined);
  assert.equal(button?.disabled, true);
  assert.equal(button?.textContent, "Looking…");
});

test("a partial find names what is still missing; a failed lookup shows the server's reason", async () => {
  handler = () => reply({ looked_for: ["lyrics", "art"], lyrics: { kind: "plain", source: "x", lines: 3, fit: "approx", preview: [] } });
  await cell(2, 4)?.children[0]?.fire("click");
  await settle(3);
  assert.equal(cell(2, 3)?.textContent, "Lyrics found, not timed (x, 3 lines) - timing may be a little off");
  assert.equal(cell(2, 3)?.className, "some");
  assert.equal(cell(2, 3)?.title, "");
  assert.equal(cell(2, 4)?.textContent, "No art found");
  assert.equal(cell(2, 4)?.className, "none");

  // a row with its button back: draw the listing again, then fail the lookup
  handler = () => reply({ configured: true, total: 1, files: [files[1]] });
  await page.el("filter").fire("input");
  await runTimers();
  await settle(3);
  assert.equal(page.el("status").textContent, "1 file");
  handler = () => reply({ detail: "No access" }, { status: 403 });
  await cell(0, 4)?.children[0]?.fire("click");
  await settle(3);
  assert.equal(cell(0, 4)?.textContent, "No access");
  assert.equal(cell(0, 4)?.className, "none");
  handler = () => { throw "weird"; };
  await page.el("filter").fire("input");
  await runTimers();
  await settle(3);
  assert.equal(page.el("status").textContent, "weird");
});

test("typing searches after a pause, once, with the trimmed query", async () => {
  handler = () => reply({ configured: true, total: 5, files });
  calls = [];
  page.el("filter").value = " la ";
  await page.el("filter").fire("input");
  page.el("filter").value = " lay ";
  await page.el("filter").fire("input");
  assert.equal(calls.length, 0);
  await runTimers();
  await settle(3);
  assert.deepEqual(calls.map((c) => c.url), ["/api/v1/music?q=lay"]);
  assert.equal(page.el("status").textContent, "Showing 3 of 5 files - narrow it down with the search.");
});

test("Find all looks each missing file up in turn and reports the count", async () => {
  handler = (url) => (url.includes("enrich") ? reply({ looked_for: ["lyrics"] }) : reply({ configured: true, total: 3, files }));
  page.el("filter").value = "";
  await page.el("filter").fire("input");
  await runTimers();
  await settle(3);
  assert.equal(rows().filter((r) => r.dataset.lookup).length, 2);
  await page.el("find-all").fire("click");
  await settle(10);
  assert.equal(page.el("status").textContent, "Looked up 2 files.");
  assert.equal(page.el("find-all").disabled, false);
  assert.equal(cell(1, 4)?.textContent, "No lyrics found");
  // with one left to find the message is singular
  handler = (url) => (url.includes("enrich") ? reply({ looked_for: [] }) : reply({ configured: true, total: 1, files: [files[1]] }));
  await page.el("filter").fire("input");
  await runTimers();
  await settle(3);
  await page.el("find-all").fire("click");
  await settle(10);
  assert.equal(page.el("status").textContent, "Looked up 1 file.");
});

test("an answer to an older search is dropped, whether it lands or fails", async () => {
  const slow: { resolve: (r: Response) => void; reject: (e: Error) => void }[] = [];
  handler = (url) => (url.includes("q=old") ? new Promise((resolve, reject) => slow.push({ resolve, reject })) : reply({ configured: true, total: 1, files: [files[0]] }));
  for (const q of ["old1", "old2", "new"]) {
    page.el("filter").value = q;
    await page.el("filter").fire("input");
    await runTimers();
    await settle(2);
  }
  assert.equal(slow.length, 2);
  const shown = page.el("status").textContent;
  slow[0]?.resolve(reply({ configured: true, total: 9, files }));
  slow[1]?.reject(new Error("late failure"));
  await settle(3);
  assert.equal(page.el("status").textContent, shown);
  assert.equal(rows().length, 1);
});

test("a folder that is not set up shows the hint instead of the table", async () => {
  handler = () => reply({ configured: false, total: 0, files: [] });
  await page.el("filter").fire("input");
  await runTimers();
  await settle(3);
  assert.equal(page.el("not-set").hidden, false);
  assert.equal(page.el("music-table").hidden, true);
  assert.equal(page.el("find-all").hidden, true);
  assert.equal(page.el("status").textContent, "");
});

// importing the chosen songs ---------------------------------------------------------------------------------------------

const pick = (row: number) => must(cell(row, 5)?.children[0]);
const reload = async () => {
  page.el("import-key").value = "k-1";
  handler = () => reply({ configured: true, total: 3, files });
  calls = [];
  page.el("filter").value = "";
  await page.el("filter").fire("input");
  await runTimers();
  await settle(3);
};
const choose = async (...rows: number[]) => {
  for (const row of rows) {
    pick(row).checked = true;
    await pick(row).fire("change");
  }
};
const importPosts = () => calls.filter((c) => c.url === "/api/v1/music/import").map((c) => JSON.parse(String(c.init?.body)).paths as string[]);
/** The server's answer to an import of one path: imported, except where the test says otherwise. */
const answer = (outcome: Record<string, { status: string; reason?: string }>) => (url: string, init?: RequestInit) => {
  if (!url.endsWith("/music/import")) return reply({ configured: true, total: 3, files });
  const [path] = JSON.parse(String(init?.body)).paths as string[];
  return reply({ results: [{ path, song_id: `s-${path}`, reason: null, status: "imported", ...outcome[path ?? ""] }] });
};

test("each row has an unticked checkbox, and the Import button says how many are chosen", async () => {
  await reload();
  assert.equal(pick(0).attributes.type, "checkbox");
  assert.equal(pick(0).checked, false);
  assert.equal(pick(0).attributes["aria-label"], "Import Ann - One");
  assert.equal(page.el("import-selected").disabled, true);
  assert.equal(page.el("import-selected").textContent, "Import selected");
  await choose(0, 2);
  assert.equal(page.el("import-selected").textContent, "Import 2 selected");
  assert.equal(page.el("import-selected").disabled, false);
  await choose(0);
  pick(0).checked = false;
  await pick(0).fire("change");
  assert.equal(page.el("import-selected").textContent, "Import 1 selected");
});

test("the header checkbox chooses every song that can still be imported, or none", async () => {
  await reload();
  page.el("select-all").checked = true;
  await page.el("select-all").fire("change");
  assert.deepEqual([0, 1, 2].map((row) => pick(row).checked), [true, true, true]);
  assert.equal(page.el("import-selected").textContent, "Import 3 selected");
  page.el("select-all").checked = false;
  await page.el("select-all").fire("change");
  assert.deepEqual([0, 1, 2].map((row) => pick(row).checked), [false, false, false]);
  assert.equal(page.el("import-selected").disabled, true);
});

test("Import sends the chosen songs one at a time, with progress, and shows each result in its row", async () => {
  await reload();
  const progress: string[] = [];
  const outcome = { "b/two.mp3": { status: "already_there" }, "c/three.mp3": { status: "failed", reason: "Not readable audio" } };
  const respond = answer(outcome);
  handler = (url, init) => {
    if (url.endsWith("/music/import")) progress.push(page.el("status").textContent);
    return respond(url, init);
  };
  page.el("select-all").checked = true;
  await page.el("select-all").fire("change");
  await page.el("import-selected").fire("click");
  await settle(10);
  assert.deepEqual(importPosts(), [["a/one.mp3"], ["b/two.mp3"], ["c/three.mp3"]]);
  assert.deepEqual(progress, ["Importing 1 of 3…", "Importing 2 of 3…", "Importing 3 of 3…"]);
  assert.equal(cell(0, 5)?.textContent, "Imported: getting it ready to sing");
  assert.equal(cell(0, 5)?.className, "found");
  assert.equal(cell(1, 5)?.textContent, "Already in your library");
  assert.equal(cell(1, 5)?.className, "found");
  assert.equal(cell(2, 5)?.textContent, "Failed: Not readable audio");
  assert.equal(cell(2, 5)?.className, "none");
  assert.equal(page.el("status").textContent, "1 imported, 1 already there, 1 failed");
  assert.equal(page.el("import-selected").disabled, true, "nothing is chosen any more");
});

test("a request that fails marks only its song and the run goes on", async () => {
  await reload();
  const respond = answer({});
  handler = (url, init) =>
    url.endsWith("/music/import") && String(init?.body).includes("a/one.mp3") ? reply({ detail: "the song catalog is not configured" }, { status: 503 }) : respond(url, init);
  await choose(0, 1);
  await page.el("import-selected").fire("click");
  await settle(10);
  assert.equal(cell(0, 5)?.textContent, "Failed: the song catalog is not configured");
  assert.equal(cell(1, 5)?.textContent, "Imported: getting it ready to sing");
  assert.equal(page.el("status").textContent, "1 imported, 1 failed");
});

test("the page says what importing does and has the controls", () => {
  const html = readFileSync(new URL("../music.html", import.meta.url), "utf8");
  assert.match(html, /id="import-selected"/);
  assert.match(html, /id="select-all"/);
  assert.match(html, /copies? .*into (the|your) (game|library)/i);
  assert.doesNotMatch(html, /Nothing here changes your files\.\s*<a/, "the page no longer claims to be read-only without saying what import does");
});

const importCalls = () => calls.filter((c) => c.url === "/api/v1/music/import");
const keyOf = (init?: RequestInit) => new Headers(init?.headers).get("X-API-Key");

test("the key field starts with the key the player already keeps for this browser tab", () => {
  assert.equal(keyAtLoad, "remembered-key");
});

test("Import sends the typed key with every request and keeps it for the next page", async () => {
  await reload();
  page.el("import-key").value = "  typed-key ";
  handler = answer({});
  await choose(0, 1);
  await page.el("import-selected").fire("click");
  await settle(10);
  assert.deepEqual(importCalls().map((c) => keyOf(c.init)), ["typed-key", "typed-key"]);
  assert.equal(session.data.get("apiKey"), "typed-key");
});

test("without a key nothing is sent: the page says to enter it, and the songs stay chosen", async () => {
  await reload();
  page.el("import-key").value = "  ";
  await choose(0);
  await page.el("import-selected").fire("click");
  await settle(10);
  assert.equal(importCalls().length, 0);
  assert.equal(page.el("status").textContent, "Enter the game's API key to import songs.");
  assert.equal(pick(0).checked, true);
  assert.equal(page.el("import-selected").disabled, false);
});

test("a key the server refuses stops the run at once, keeps the songs chosen and does not keep the key", async () => {
  session.data.set("apiKey", "old");
  await reload();
  page.el("import-key").value = "wrong";
  handler = (url) => (url.endsWith("/music/import") ? reply({ detail: "Missing or invalid API key" }, { status: 401 }) : reply({ configured: true, total: 3, files }));
  await choose(0, 1, 2);
  await page.el("import-selected").fire("click");
  await settle(10);
  assert.equal(importCalls().length, 1, "the other two would meet the same answer");
  assert.equal(page.el("status").textContent, "That API key was not accepted.");
  assert.deepEqual([0, 1, 2].map((row) => pick(row).checked), [true, true, true]);
  assert.equal(cell(0, 5)?.children[0], pick(0), "no result was written over the checkbox");
  assert.equal(session.data.get("apiKey"), "old");
  assert.equal(page.el("import-selected").disabled, false, "ready to try again with another key");
});

test("the page has a password field for the key", () => {
  const html = readFileSync(new URL("../music.html", import.meta.url), "utf8");
  assert.match(html, /<input id="import-key" type="password"[^>]*aria-label="API key"/);
});

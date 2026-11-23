import { test } from "node:test";
import assert from "node:assert/strict";
import { installPage, setGlobal, settle } from "./fake-dom.ts";
import { reply } from "./helpers.ts";

const page = installPage(["filter", "find-all", "status", "not-set", "music-table", "music-rows"], { "find-all": "button", filter: "input" });

// timers the test runs by hand (the filter waits 250 ms after the last keystroke)
let timers = new Map<number, () => void>();
let nextTimer = 1;
setGlobal("setTimeout", (fn: () => void) => {
  timers.set(nextTimer, fn);
  return nextTimer++;
});
setGlobal("clearTimeout", (id: number) => void timers.delete(id));
const runTimers = async () => {
  const due = [...timers.values()];
  timers = new Map();
  for (const fn of due) fn();
  await new Promise((resolve) => setImmediate(resolve));
};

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

import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { installHomePage } from "./fake-home.ts";
import { memoryStorage, reply } from "./helpers.ts";

const page = installHomePage();
setGlobal("sessionStorage", memoryStorage({}));
for (const id of ["has-lyrics", "has-pitch", "select-all"]) page.el(id).checked = false;
page.el("lookup-bar").hidden = true; // the page's markup hides it until the session is a host's
page.el("stop-lookup").hidden = true;

let withLyrics = false;
let lookups: unknown[] = [];
let answer = (): Response | Promise<Response> => reply({ checked: 0, found: 0, remaining: 0 });
let listed = 0;
setGlobal("fetch", async (url: string, init?: RequestInit) => {
  if (url.startsWith("/api/v1/songs")) return reply([]);
  if (url.startsWith("/api/v1/music/lookup")) {
    lookups.push(JSON.parse(String(init?.body)));
    return answer();
  }
  if (url.startsWith("/api/v1/music/files")) {
    listed++;
    return reply({ configured: true, total: 1, files: [{ file_id: 1, path: "a.mp3", root_path: "a.mp3", title: "Alpha", lyrics: withLyrics ? "synced" : null, has_pitch: false, song_id: null }] });
  }
  return reply({ host: true, name: "h" }); // /api/v1/me: a signed-in host
});

await import("../js/home-page.js");
await settle(5);

const text = (id: string) => page.el(id).textContent;
const lyricsCell = () => page.el("library-rows").children[0]?.children[2]?.textContent;
const batchesOf = (...batches: object[]) => {
  const queue = [...batches];
  answer = () => reply(queue.shift() ?? { checked: 0, found: 0, remaining: 0 });
};

test("the lookup control shows for a host only", () => {
  assert.equal(page.el("lookup-bar").hidden, false);
});

test("Find lyrics online asks batch after batch, shows running totals, then reloads the files so the badges update", async () => {
  lookups = [];
  listed = 0;
  assert.equal(lyricsCell(), "No lyrics");
  batchesOf({ checked: 20, found: 5, remaining: 20 }, { checked: 20, found: 4, failed: 1, remaining: 0 });
  withLyrics = true;
  await page.el("find-lyrics").fire("click");
  await settle(10);
  assert.deepEqual(lookups, [{ limit: 20 }, { limit: 20 }]);
  assert.equal(text("lookup-status"), "Done. Checked 40, found 9, 1 failed.");
  assert.equal(listed, 1, "the folder files are read again");
  assert.equal(lyricsCell(), "Lyrics");
  assert.equal(page.el("find-lyrics").disabled, false);
  assert.equal(page.el("stop-lookup").hidden, true);
});

test("Stop ends the run after the batch in flight, and the totals so far stay on the page", async () => {
  lookups = [];
  let release = (): void => undefined;
  const gate = new Promise<void>((resolve) => (release = resolve));
  answer = async () => (await gate, reply({ checked: 20, found: 2, remaining: 60 }));
  await page.el("find-lyrics").fire("click");
  await settle(3);
  assert.equal(page.el("find-lyrics").disabled, true);
  assert.equal(page.el("stop-lookup").hidden, false);
  await page.el("stop-lookup").fire("click");
  release();
  await settle(10);
  assert.equal(lookups.length, 1);
  assert.equal(text("lookup-status"), "Stopped. Checked 20, found 2, 60 left.");
  assert.equal(page.el("find-lyrics").disabled, false);
});

test("a run whose batch failed and found nothing stops and says LRCLIB could not be reached", async () => {
  lookups = [];
  batchesOf({ checked: 20, found: 0, failed: 20, remaining: 40 }, { checked: 20, found: 0, remaining: 0 });
  await page.el("find-lyrics").fire("click");
  await settle(10);
  assert.equal(lookups.length, 1);
  assert.equal(text("lookup-status"), "Stopped: LRCLIB could not be asked about 20 files. Checked 20, found 0, 20 failed, 40 left.");
});

test("when online lookups are switched off the page says so plainly", async () => {
  answer = () => reply({ detail: "Online lookups are switched off (ENRICH_ONLINE=0)" }, { status: 503 });
  await page.el("find-lyrics").fire("click");
  await settle(10);
  assert.equal(text("lookup-status"), "Online lookups are switched off (ENRICH_ONLINE=0)");
  assert.equal(page.el("find-lyrics").disabled, false);
});

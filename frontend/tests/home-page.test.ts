import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { installHomePage } from "./fake-home.ts";
import { memoryStorage, must, reply } from "./helpers.ts";

const page = installHomePage();
const timers = manualTimers();
for (const id of ["has-lyrics", "has-pitch", "select-all"]) page.el(id).checked = false; // a real checkbox starts unticked; the fake's starts ticked

const songs = [
  { song_id: "s1", title: "Alpha", artist: "Ann", status: "completed", has_lyrics: true },
  { song_id: "s2", title: "Beta", status: "processing", has_lyrics: false },
];
const files = [
  { file_id: 1, path: "a.mp3", root_path: "m/a.mp3", title: "Alpha", artist: "Ann", lyrics: "synced", has_pitch: true, song_id: "s1" },
  { file_id: 2, path: "b.mp3", root_path: "m/b.mp3", title: "Gamma", lyrics: null, has_pitch: false, song_id: null },
  { file_id: 3, path: "c.mp3", root_path: "m/c.mp3", title: "Delta", lyrics: "plain", has_pitch: null, song_id: null },
];
let calls: { url: string; init?: RequestInit }[] = [];
let statuses: Record<string, string> = {};
let handler = (url: string, init?: RequestInit): Response | Promise<Response> => {
  if (url.startsWith("/api/v1/songs")) return reply(songs);
  if (url.startsWith("/api/v1/music/files/import")) {
    const [id] = JSON.parse(String(init?.body)).ids as number[];
    return reply({ results: [{ file_id: id, path: `m/${id}`, status: "imported", song_id: `new-${id}`, reason: null }] });
  }
  if (url.startsWith("/api/v1/music/files")) return reply({ configured: true, total: 3, files });
  if (url.startsWith("/songs/")) return reply({ status: statuses[url.split("/")[2] ?? ""] ?? "completed", stages: {} });
  if (url === "/api/v1/me") return reply({ player_id: "p", name: "Ann", host: true });
  return reply({}, { status: 401 });
};
setGlobal("fetch", async (url: string, init?: RequestInit) => {
  calls.push({ url, init });
  return handler(url, init);
});

await import("../js/home-page.js");
await settle(5);

const rows = () => page.el("library-rows").children;
const cell = (row: number, col: number) => rows()[row]?.children[col];
const titles = () => rows().map((r) => r.children[1]?.children[0]?.textContent);
const search = async (q: string) => {
  page.el("search").value = q;
  await page.el("search").fire("input");
  await timers.run();
  await settle(5);
};

test("the library opens on catalog songs and folder files together, each said to be in the game or in your folders", () => {
  assert.deepEqual(calls.slice(0, 2).map((c) => c.url).sort(), ["/api/v1/music/files?page_size=200", "/api/v1/songs?sort=newest&limit=200&offset=0"]);
  assert.deepEqual(titles(), ["Ann - Alpha", "Beta", "Gamma", "Delta"]);
  assert.equal(page.el("status").textContent, "4 songs");
  assert.equal(page.el("library-table").hidden, false);
  assert.equal(cell(0, 2)?.textContent, "In the game and your folders");
  assert.equal(cell(1, 2)?.textContent, "In the game");
  assert.equal(cell(2, 2)?.textContent, "In your folders");
  assert.equal(cell(0, 3)?.textContent, "Lyrics");
  assert.equal(cell(2, 3)?.textContent, "No lyrics");
  assert.equal(cell(0, 4)?.textContent, "Pitch");
  assert.equal(cell(2, 4)?.textContent, "No pitch");
  assert.equal(cell(3, 4)?.textContent, "Not known");
});

test("only folder files that are not in the game can be chosen, each with a name for its checkbox", () => {
  assert.equal(cell(0, 6)?.children.length, 0);
  assert.equal(cell(1, 6)?.children.length, 0);
  assert.equal(cell(2, 6)?.children[0]?.attributes["aria-label"], "Add Gamma to the game");
  assert.equal(cell(0, 5)?.children[0]?.href, "player.html?id=s1");
  assert.equal(cell(1, 5)?.textContent, "being prepared");
});

test("typing searches both sources once after a pause", async () => {
  calls = [];
  page.el("search").value = " alp ";
  await page.el("search").fire("input");
  assert.equal(calls.length, 0);
  await timers.run();
  await settle(5);
  assert.deepEqual(calls.map((c) => c.url).sort(), ["/api/v1/music/files?q=alp&page_size=200", "/api/v1/songs?q=alp&sort=newest&limit=200&offset=0"]);
  await search("");
});

test("catalog songs beyond the first page are loaded too, so the filters see them", async () => {
  const many = Array.from({ length: 250 }, (_, i) => ({ song_id: `m${i}`, title: `Many ${i}`, status: "completed", has_lyrics: i === 249 }));
  const before = handler;
  handler = (url, init) => {
    if (!url.startsWith("/api/v1/songs")) return before(url, init);
    const offset = Number(new URL(url, "http://x").searchParams.get("offset"));
    return reply(many.slice(offset, offset + 200), { headers: { "X-Total-Count": "250" } });
  };
  calls = [];
  await search("many");
  handler = before;
  assert.deepEqual(calls.filter((c) => c.url.startsWith("/api/v1/songs")).map((c) => c.url), ["/api/v1/songs?q=many&sort=newest&limit=200&offset=0", "/api/v1/songs?q=many&sort=newest&limit=200&offset=200"]);
  page.el("has-lyrics").checked = true;
  await page.el("has-lyrics").fire("change");
  assert.ok(titles().includes("Many 249"));
  page.el("has-lyrics").checked = false;
  await page.el("has-lyrics").fire("change");
  await search("");
});

test("the filters narrow the list without asking the server again", async () => {
  calls = [];
  page.el("where").value = "folders";
  await page.el("where").fire("change");
  assert.deepEqual(titles(), ["Ann - Alpha", "Gamma", "Delta"]);
  page.el("where").value = "game";
  await page.el("where").fire("change");
  assert.deepEqual(titles(), ["Ann - Alpha", "Beta"]);
  page.el("where").value = "all";
  await page.el("where").fire("change");
  page.el("has-lyrics").checked = true;
  await page.el("has-lyrics").fire("change");
  assert.deepEqual(titles(), ["Ann - Alpha", "Delta"]);
  page.el("has-pitch").checked = true;
  await page.el("has-pitch").fire("change");
  assert.deepEqual(titles(), ["Ann - Alpha"]);
  assert.equal(page.el("status").textContent, "1 of 4 songs");
  page.el("has-lyrics").checked = false;
  await page.el("has-lyrics").fire("change");
  page.el("has-pitch").checked = false;
  await page.el("has-pitch").fire("change");
  assert.equal(calls.length, 0);
  assert.equal(rows().length, 4);
});

test("several chosen files are processed one after another and each row shows how it is getting on", async () => {
  const pick = (row: number) => must(cell(row, 6)?.children[0]);
  assert.equal(page.el("process-selected").disabled, true);
  for (const row of [2, 3]) {
    pick(row).checked = true;
    await pick(row).fire("change");
  }
  assert.equal(page.el("process-selected").textContent, "Add 2 selected to the game");
  statuses = { "new-2": "completed", "new-3": "failed" };
  calls = [];
  await page.el("process-selected").fire("click");
  await settle(10);
  const posts = calls.filter((c) => c.url === "/api/v1/music/files/import").map((c) => JSON.parse(String(c.init?.body)).ids);
  assert.deepEqual(posts, [[2], [3]]);
  assert.equal(cell(2, 5)?.textContent, "Ready to sing");
  assert.equal(cell(2, 5)?.children[0]?.href, "player.html?id=new-2");
  assert.equal(cell(3, 5)?.textContent, "Failed to prepare");
  assert.equal(page.el("status").textContent, "2 imported");
  assert.equal(cell(2, 6)?.children.length, 0);
  assert.equal(page.el("process-selected").disabled, true);
});

test("a refused host session stops the run and keeps the rest chosen", async () => {
  await search("");
  handler = (url) => (url.startsWith("/api/v1/music/files/import") ? reply({}, { status: 401 }) : url.startsWith("/api/v1/songs") ? reply(songs) : reply({ configured: true, total: 3, files }));
  const pick = (row: number) => must(cell(row, 6)?.children[0]);
  for (const row of [2, 3]) {
    pick(row).checked = true;
    await pick(row).fire("change");
  }
  await page.el("process-selected").fire("click");
  await settle(10);
  assert.match(page.el("status").textContent, /^Sign in again as a host to do this\./);
  assert.equal(pick(2).checked, true);
  assert.equal(page.el("process-selected").disabled, false);
});

test("without a music folder the list is the catalog alone and says how to add one", async () => {
  handler = (url) => (url.startsWith("/api/v1/songs") ? reply(songs) : reply({ configured: false, total: 0, files: [] }));
  await search("x");
  assert.equal(page.el("not-set").hidden, false);
  assert.deepEqual(titles(), ["Ann - Alpha", "Beta"]);
});

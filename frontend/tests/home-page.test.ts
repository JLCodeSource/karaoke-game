import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { installHomePage } from "./fake-home.ts";
import { must, reply } from "./helpers.ts";

const page = installHomePage();
const timers = manualTimers();
for (const id of ["has-lyrics", "has-pitch", "select-all"]) page.el(id).checked = false; // a real checkbox starts unticked; the fake's starts ticked

interface Song {
  song_id: string;
  title: string;
  artist?: string;
  status: string;
  has_lyrics: boolean;
}
interface File {
  file_id: number;
  path: string;
  root_path: string;
  title: string;
  artist?: string;
  lyrics: string | null;
  has_pitch: boolean | null;
  song_id: string | null;
}
const songs: Song[] = [{ song_id: "s1", title: "Alpha", artist: "Ann", status: "completed", has_lyrics: true }];
const files: File[] = [
  { file_id: 1, path: "a.mp3", root_path: "m/a.mp3", title: "Alpha", artist: "Ann", lyrics: "synced", has_pitch: true, song_id: "s1" },
  { file_id: 2, path: "b.mp3", root_path: "m/b.mp3", title: "Gamma", artist: "Gus", lyrics: null, has_pitch: false, song_id: null },
  { file_id: 3, path: "c.mp3", root_path: "m/c.mp3", title: "Delta", lyrics: "plain", has_pitch: null, song_id: null },
];
let calls: { url: string; init?: RequestInit }[] = [];
const failures: Record<string, string> = {};
const baseHandler = (url: string, init?: RequestInit): Response | Promise<Response> => {
  if (url.endsWith("/reprocess")) {
    const song = must(songs.find((s) => url.includes(`/${s.song_id}/`)));
    song.status = "queued";
    return reply({}, { status: 202 });
  }
  if (url.startsWith("/api/v1/songs")) return reply(songs);
  if (url.startsWith("/api/v1/music/files/import")) {
    const [id] = JSON.parse(String(init?.body)).ids as number[];
    const file = must(files.find((f) => f.file_id === id));
    file.song_id = `new-${id}`;
    songs.push({ song_id: `new-${id}`, title: file.title, status: "queued", has_lyrics: false });
    return reply({ results: [{ file_id: id, path: `m/${id}`, status: "imported", song_id: `new-${id}`, reason: null }] });
  }
  if (url.startsWith("/api/v1/music/files")) return reply({ configured: true, total: files.length, files });
  if (url.startsWith("/songs/")) {
    const id = url.split("/")[2] ?? "";
    const status = songs.find((s) => s.song_id === id)?.status ?? "completed";
    return reply(status === "failed" ? { status, error: failures[id], stages: { separation: "error" } } : { status, stages: {} });
  }
  if (url === "/api/v1/me") return reply({ player_id: "p", name: "Ann", host: true });
  return reply({}, { status: 401 });
};
let handler = baseHandler;
setGlobal("fetch", async (url: string, init?: RequestInit) => {
  calls.push({ url, init });
  return handler(url, init);
});

await import("../js/home-page.js");
await settle(5);

const rows = () => page.el("library-rows").children;
const cell = (row: number, col: number) => rows()[row]?.children[col];
const titles = () => rows().map((r) => r.children[1]?.children[0]?.textContent);
const queue = () => page.el("queue-list").children.map((li) => li.textContent);
const tab = (name: "ready" | "pool") => page.el(`tab-${name}`);
const choose = async (name: "ready" | "pool") => {
  await tab(name).fire("click");
  await settle(2);
};
const search = async (q: string) => {
  page.el("search").value = q;
  await page.el("search").fire("input");
  await timers.run();
  await settle(5);
};

test("the library opens on the songs ready to sing, and says how many are ready and how many files are not yet processed", () => {
  assert.deepEqual(calls.slice(0, 2).map((c) => c.url).sort(), ["/api/v1/music/files?page_size=200", "/api/v1/songs?sort=newest&limit=200&offset=0"]);
  assert.equal(tab("ready").textContent, "Ready to sing (1)");
  assert.equal(tab("pool").textContent, "Your music, not yet processed (2)");
  assert.equal(tab("ready").attributes["aria-selected"], "true");
  assert.equal(tab("pool").attributes["aria-selected"], "false");
  assert.equal(page.el("view-panel").attributes["aria-labelledby"], "tab-ready");
  assert.equal(page.el("library-table").hidden, false);
  assert.deepEqual(titles(), ["Ann - Alpha"]);
  assert.equal(page.el("status").textContent, "1 song");
  assert.equal(cell(0, 4)?.children[0]?.href, "player.html?id=s1");
  assert.equal(cell(0, 4)?.children[0]?.textContent, "Sing now");
  assert.equal(cell(0, 4)?.children[1]?.textContent, "Add to queue");
  assert.equal(page.el("queue").hidden, true);
  assert.equal(page.el("pick-head").hidden, true, "nothing is chosen from the ready songs");
  assert.equal(cell(0, 5), undefined);
});

test("the pool lists each file with the title and artist from its tags and whether lyrics were found, and each can be chosen", async () => {
  await choose("pool");
  assert.equal(tab("pool").attributes["aria-selected"], "true");
  assert.equal(page.el("view-panel").attributes["aria-labelledby"], "tab-pool");
  assert.deepEqual(titles(), ["Gus - Gamma", "Delta"]);
  assert.equal(cell(0, 2)?.textContent, "No lyrics");
  assert.equal(cell(1, 2)?.textContent, "Lyrics");
  assert.equal(cell(0, 3)?.textContent, "No pitch");
  assert.equal(cell(1, 3)?.textContent, "Not known");
  assert.equal(page.el("pick-head").hidden, false);
  assert.equal(cell(0, 5)?.children[0]?.attributes["aria-label"], "Add Gamma to the game");
  assert.equal(page.el("status").textContent, "2 songs");
});

test("the tabs move with the arrow keys, Home and End", async () => {
  await tab("pool").fire("keydown", { key: "ArrowLeft" });
  assert.equal(tab("ready").attributes["aria-selected"], "true");
  await tab("ready").fire("keydown", { key: "ArrowRight" });
  assert.equal(tab("pool").attributes["aria-selected"], "true");
  assert.equal(tab("pool").focused > 0, true);
  await tab("pool").fire("keydown", { key: "Home" });
  assert.equal(tab("ready").attributes["aria-selected"], "true");
  await tab("ready").fire("keydown", { key: "End" });
  assert.equal(tab("pool").attributes["aria-selected"], "true");
  assert.equal(tab("pool").attributes.tabindex, "0");
  assert.equal(tab("ready").attributes.tabindex, "-1");
  await choose("ready");
});

test("Add to queue puts a ready song in the night's queue, the signed-in player as its singer", async () => {
  const add = must(cell(0, 4)?.children[1]);
  assert.equal(add.attributes["aria-label"], "Add Alpha to the queue");
  calls = [];
  handler = (url, init) => (url === "/api/v1/queue" ? reply({ entry_id: "e1", song_id: "s1", title: "Alpha" }, { status: 201 }) : baseHandler(url, init));
  await add.fire("click");
  await settle(3);
  const sent = must(calls.find((c) => c.url === "/api/v1/queue"));
  assert.equal(sent.init?.method, "POST");
  assert.deepEqual(JSON.parse(String(sent.init?.body)), { song_id: "s1", singers: ["Ann"], fair: true });
  assert.equal(page.el("status").textContent, "Added Alpha to the queue.");
  handler = (url, init) => (url === "/api/v1/queue" ? reply({ detail: "no catalog" }, { status: 503 }) : baseHandler(url, init));
  await add.fire("click");
  await settle(3);
  assert.equal(page.el("status").textContent, "The shared queue needs the catalog database.");
  handler = baseHandler;
});

test("the singers named beside the queue take the turn, and fair rotation can be turned off", async () => {
  page.el("tonight-singer").value = "Bob & Cat";
  page.el("tonight-fair").checked = false;
  calls = [];
  handler = (url, init) => (url === "/api/v1/queue" ? reply({ entry_id: "e2", song_id: "s1", title: "Alpha" }, { status: 201 }) : baseHandler(url, init));
  await must(cell(0, 4)?.children[1]).fire("click");
  await settle(3);
  assert.deepEqual(JSON.parse(String(must(calls.find((c) => c.url === "/api/v1/queue")).init?.body)), { song_id: "s1", singers: ["Bob", "Cat"], fair: false });
  page.el("tonight-singer").value = "";
  page.el("tonight-fair").checked = true;
  handler = baseHandler;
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
  assert.equal(tab("ready").textContent, "Ready to sing (250)");
  page.el("has-lyrics").checked = true;
  await page.el("has-lyrics").fire("change");
  assert.deepEqual(titles(), ["Many 249"]);
  page.el("has-lyrics").checked = false;
  await page.el("has-lyrics").fire("change");
  await search("");
});

test("the lyrics and pitch filters narrow the view you are in, without asking the server again", async () => {
  calls = [];
  await choose("pool");
  page.el("has-lyrics").checked = true;
  await page.el("has-lyrics").fire("change");
  assert.deepEqual(titles(), ["Delta"]);
  assert.equal(page.el("status").textContent, "1 of 2 songs");
  assert.equal(tab("pool").textContent, "Your music, not yet processed (2)", "the count is of the view, not of the filter");
  page.el("has-pitch").checked = true;
  await page.el("has-pitch").fire("change");
  assert.deepEqual(titles(), []);
  await choose("ready");
  assert.deepEqual(titles(), ["Ann - Alpha"], "Alpha has lyrics and pitch");
  page.el("has-pitch").checked = false;
  await page.el("has-pitch").fire("change");
  page.el("has-lyrics").checked = false;
  await page.el("has-lyrics").fire("change");
  assert.equal(calls.length, 0);
});

test("chosen files join the processing queue, which the server keeps, and each moves to Ready to sing as it finishes", async () => {
  await choose("pool");
  const pick = (row: number) => must(cell(row, 5)?.children[0]);
  assert.equal(page.el("process-selected").disabled, true);
  for (const row of [0, 1]) {
    pick(row).checked = true;
    await pick(row).fire("change");
  }
  assert.equal(page.el("process-selected").textContent, "Add 2 selected to the game");
  calls = [];
  await page.el("process-selected").fire("click");
  await settle(10);
  const posts = calls.filter((c) => c.url === "/api/v1/music/files/import").map((c) => JSON.parse(String(c.init?.body)).ids);
  assert.deepEqual(posts, [[2], [3]]);
  assert.equal(page.el("status").textContent, "2 imported");
  assert.deepEqual(titles(), [], "nothing is left in the pool");
  assert.equal(tab("pool").textContent, "Your music, not yet processed (0)");
  assert.equal(page.el("queue").hidden, false);
  assert.equal(page.el("queue-title").textContent, "Processing queue (2)");
  assert.deepEqual(queue(), ["Gamma: waiting in line", "Delta: waiting in line"]);

  must(songs.find((s) => s.song_id === "new-2")).status = "processing";
  await timers.run();
  await settle(5);
  assert.deepEqual(queue(), ["Gamma: being prepared", "Delta: waiting in line"]);

  for (const s of songs) if (s.song_id === "new-2") s.status = "completed";
  await timers.run();
  await settle(5);
  assert.equal(tab("ready").textContent, "Ready to sing (2)");
  assert.deepEqual(queue(), ["Delta: waiting in line"]);
  await choose("ready");
  assert.deepEqual(titles(), ["Ann - Alpha", "Gamma"]);
  assert.equal(cell(1, 4)?.children[0]?.href, "player.html?id=new-2");

  must(songs.find((s) => s.song_id === "new-3")).status = "completed";
  await timers.run();
  await settle(5);
  assert.equal(page.el("queue").hidden, true);
  assert.equal(titles().length, 3);
  assert.equal(timers.pending.length, 0, "nothing is left to wait for, so nothing is polled");
});

test("a song that failed says why and can be tried again", async () => {
  songs.push({ song_id: "bad", title: "Broken", status: "failed", has_lyrics: false });
  failures.bad = "No vocals found";
  await search("");
  assert.equal(page.el("queue").hidden, false);
  assert.deepEqual(queue(), ["Broken: failedIt failed while separating vocals: No vocals found.Try again"]);
  assert.equal(timers.pending.length, 0, "a failed song alone is not polled");
  const again = must(page.el("queue-list").children[0]?.children.find((c) => c.tagName === "BUTTON"));
  assert.equal(again.attributes["aria-label"], "Try Broken again");
  calls = [];
  await again.fire("click");
  await settle(10);
  assert.ok(calls.some((c) => c.url === "/api/v1/songs/bad/reprocess" && c.init?.method === "POST"));
  assert.deepEqual(queue(), ["Broken: waiting in line"]);
  assert.equal(timers.pending.length, 1, "it is followed again until it is ready");
});

test("a refusal to try again is said, and the song stays in the queue as failed", async () => {
  must(songs.find((s) => s.song_id === "bad")).status = "failed";
  await search("");
  const before = handler;
  handler = (url, init) => (url.endsWith("/reprocess") ? reply({}, { status: 403 }) : before(url, init));
  const again = must(page.el("queue-list").children[0]?.children.find((c) => c.tagName === "BUTTON"));
  await again.fire("click");
  await settle(10);
  handler = before;
  assert.match(page.el("status").textContent, /Only a host can retry/);
  assert.match(queue()[0] ?? "", /^Broken: failed/);
  songs.pop();
  await search("");
});

test("a refused host session stops the run and keeps the rest chosen", async () => {
  files.push({ file_id: 4, path: "d.mp3", root_path: "m/d.mp3", title: "Eps", lyrics: null, has_pitch: null, song_id: null });
  files.push({ file_id: 5, path: "e.mp3", root_path: "m/e.mp3", title: "Zeta", lyrics: null, has_pitch: null, song_id: null });
  await search("");
  await choose("pool");
  const before = handler;
  handler = (url, init) => (url.startsWith("/api/v1/music/files/import") ? reply({}, { status: 401 }) : before(url, init));
  const pick = (row: number) => must(cell(row, 5)?.children[0]);
  for (const row of [0, 1]) {
    pick(row).checked = true;
    await pick(row).fire("change");
  }
  await page.el("process-selected").fire("click");
  await settle(10);
  handler = before;
  assert.match(page.el("status").textContent, /^Sign in again as a host to do this\./);
  assert.equal(pick(0).checked, true);
  assert.equal(page.el("process-selected").disabled, false);
});

test("without a music folder the library is the catalog alone and says how to add one", async () => {
  const before = handler;
  handler = (url, init) => (url.startsWith("/api/v1/music/files") ? reply({ configured: false, total: 0, files: [] }) : before(url, init));
  await search("x");
  handler = before;
  assert.equal(page.el("not-set").hidden, false);
  assert.equal(tab("pool").textContent, "Your music, not yet processed (0)");
});

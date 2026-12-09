// The "Your music" page's folders, for a signed-in host: list, add by browsing, rescan with progress, remove.
import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { installMusicPage } from "./fake-music.ts";
import { memoryStorage, must, reply } from "./helpers.ts";

const page = installMusicPage();
setGlobal("sessionStorage", memoryStorage({}));
const timers = manualTimers();

const jazz = { folder_id: 1, path: "Jazz", label: "Jazz", added_by: "Ann", created_at: "2026-12-06T10:00:00+00:00", last_scan_at: "2026-12-06T10:05:00+00:00", scan_status: "done", file_count: 3 };
let folders = [jazz];
let calls: { url: string; method: string; body?: unknown }[] = [];
const scans = [
  { job_id: "j1", state: "running", total: 40, processed: 12, counts: { added: 0, updated: 0, unchanged: 0, removed: 0 } },
  { job_id: "j1", state: "done", total: 40, processed: 40, counts: { added: 3, updated: 1, unchanged: 36, removed: 0 } },
];
let polled = 0;
let refusal: string | null = null;

setGlobal("fetch", async (url: string, init?: RequestInit) => {
  const method = init?.method ?? "GET";
  calls.push({ url, method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
  if (url === "/api/v1/me") return reply({ player_id: "p", name: "Ann", host: true });
  if (url === "/api/v1/music/folders" && method === "GET") return reply({ configured: true, folders });
  if (url === "/api/v1/music/folders" && method === "POST") {
    if (refusal) return reply({ detail: refusal }, { status: 409 });
    const added = { ...jazz, folder_id: 2, path: String((JSON.parse(String(init?.body)) as { path: string }).path), label: "Invented Band", scan_status: "never", file_count: 0 };
    folders = [...folders, added];
    return reply(added, { status: 201 });
  }
  if (url === "/api/v1/music/folders/1" && method === "DELETE") {
    folders = [];
    return new Response(null, { status: 204 });
  }
  if (url === "/api/v1/music/browse") return reply({ path: ".", parent: null, folders: [{ name: "Invented Band", path: "Invented Band" }, { name: "Jazz", path: "Jazz" }] });
  if (url === "/api/v1/music/browse?path=Invented+Band") return reply({ path: "Invented Band", parent: ".", folders: [] });
  if (url === "/api/v1/music/browse?path=Jazz") return reply({ path: "Jazz", parent: ".", folders: [] });
  if (url === "/api/v1/music/scan" && method === "POST") return reply(scans[0], { status: 202 });
  if (url === "/api/v1/music/scan/j1") return reply(scans[Math.min(polled++, scans.length - 1)]);
  if (url.startsWith("/api/v1/music/files")) return reply({ configured: true, total: 0, files: [] });
  return reply({ detail: `unexpected ${method} ${url}` }, { status: 500 });
});

await import("../js/music-page.js");
await settle(6);

const list = () => page.el("folder-list").children;
const buttons = (row: number) => list()[row]?.children.filter((c) => c.tagName === "BUTTON") ?? [];
const names = (id: string) => page.el(id).children.map((li) => li.textContent);
const choose = async (name: string) => {
  const item = page.el("browse-list").children.find((li) => li.textContent === name);
  await must(item?.children[0] ?? item).fire("click");
  await settle(4);
};

test("a host sees each folder in words, with Rescan and Remove, and the tools to add one", () => {
  assert.equal(list().length, 1);
  assert.equal(list()[0]?.children[0]?.textContent, "Jazz: 3 files");
  assert.deepEqual(buttons(0).map((b) => b.textContent), ["Rescan", "Remove"]);
  assert.match(buttons(0)[1]?.title ?? "", /files are not touched/);
  assert.equal(page.el("folder-tools").hidden, false);
  assert.equal(page.el("browser").hidden, true);
  assert.equal(page.el("folder-signin").hidden, true, "a host is not asked to sign in");
});

test("Add a folder opens the browser at the root and lists the subfolders; choosing one goes into it", async () => {
  await page.el("add-folder").fire("click");
  await settle(4);
  assert.equal(page.el("browser").hidden, false);
  assert.deepEqual(names("browse-list"), ["Invented Band", "Jazz"]);
  assert.equal(page.el("browse-path").textContent, ".");
  assert.equal(page.el("browse-up").hidden, true);
  await choose("Invented Band");
  assert.equal(calls.at(-1)?.url, "/api/v1/music/browse?path=Invented+Band");
  assert.equal(page.el("browse-path").textContent, "Invented Band");
  assert.equal(page.el("browse-up").hidden, false);
  await page.el("browse-up").fire("click");
  await settle(4);
  assert.equal(page.el("browse-path").textContent, ".");
});

test("Add this folder adds it, scans it, shows the progress and refreshes the lists when the scan is done", async () => {
  polled = 0;
  await choose("Invented Band");
  calls = [];
  await page.el("browse-add").fire("click");
  await settle(6);
  assert.deepEqual(calls.slice(0, 2).map((c) => [c.method, c.url, c.body]), [
    ["POST", "/api/v1/music/folders", { path: "Invented Band" }],
    ["POST", "/api/v1/music/scan", { folder_id: 2 }],
  ]);
  assert.equal(page.el("browser").hidden, true);
  assert.equal(page.el("folder-status").textContent, "Scanning: 12 of 40 files…");
  await timers.run();
  await settle(4);
  assert.equal(page.el("folder-status").textContent, "Scanning: 12 of 40 files…");
  await timers.run();
  await settle(6);
  assert.equal(page.el("folder-status").textContent, "Scan finished: 3 new, 1 changed, 36 unchanged");
  assert.equal(names("folder-list").length, 2);
  assert.ok(calls.some((c) => c.method === "GET" && c.url === "/api/v1/music/folders"), "the folders are read again");
  assert.ok(calls.some((c) => c.url.startsWith("/api/v1/music/files")), "and so are the files");
  assert.equal(timers.pending.length, 0, "it stops polling");
});

test("Rescan on a folder and Rescan all start a scan of that folder or of all of them", async () => {
  polled = 0;
  calls = [];
  await must(buttons(0)[0]).fire("click");
  await settle(4);
  assert.deepEqual(calls[0], { url: "/api/v1/music/scan", method: "POST", body: { folder_id: 1 } });
  await timers.run();
  await timers.run();
  await settle(6);
  polled = 0;
  calls = [];
  await page.el("rescan-all").fire("click");
  await settle(4);
  assert.deepEqual(calls[0], { url: "/api/v1/music/scan", method: "POST", body: {} });
  await timers.run();
  await timers.run();
  await settle(6);
});

test("Remove forgets a folder, redraws the list and says the files are not touched", async () => {
  calls = [];
  await must(buttons(0)[1]).fire("click");
  await settle(6);
  assert.deepEqual(calls[0], { url: "/api/v1/music/folders/1", method: "DELETE", body: undefined });
  assert.equal(list().length, 0);
});

test("a refusal from the server is shown and the browser stays open; Cancel closes it", async () => {
  refusal = "That folder is already in the list";
  await page.el("add-folder").fire("click");
  await settle(4);
  await choose("Jazz");
  await page.el("browse-add").fire("click");
  await settle(4);
  assert.equal(page.el("folder-status").textContent, "That folder is already in the list");
  assert.equal(page.el("browser").hidden, false);
  await page.el("browse-close").fire("click");
  assert.equal(page.el("browser").hidden, true);
});

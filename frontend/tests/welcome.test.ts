// The first-run guide: each state the server can be in, from "no host yet" to "choose songs in the library".
import { test } from "node:test";
import assert from "node:assert/strict";
import { installPage, manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { reply } from "./helpers.ts";
import { showGuide } from "../js/welcome.ts";

const IDS = [
  "guide-status", "step-host", "step-music", "step-songs", "step-sing",
  "host-new", "host-signin", "music-mount", "music-pick", "songs-go",
  "pick-list", "pick-all", "pick-empty", "pick-status", "songs-note",
];
const TAGS = { "pick-list": "ul", "pick-all": "button", "step-host": "li", "step-music": "li", "step-songs": "li", "step-sing": "li" };

interface World { host_exists: boolean; music_mounted: boolean; folders_chosen: boolean; signedInHost: boolean; subfolders: string[]; firstRunStatus?: number }
const timers = manualTimers();
let calls: { url: string; method: string; body?: unknown }[] = [];
let world: World;

function open(w: Partial<World> = {}) {
  world = { host_exists: true, music_mounted: true, folders_chosen: false, signedInHost: true, subfolders: ["Invented Band", "Jazz"], ...w };
  calls = [];
  const page = installPage(IDS, TAGS);
  for (const id of ["host-new", "host-signin", "music-mount", "music-pick", "songs-go", "pick-empty"]) page.el(id).hidden = true;
  setGlobal("fetch", async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    calls.push({ url, method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    if (url === "/api/v1/first-run") return world.firstRunStatus ? reply({}, { status: world.firstRunStatus }) : reply({ host_exists: world.host_exists, music_mounted: world.music_mounted, folders_chosen: world.folders_chosen });
    if (url === "/api/v1/me") return world.signedInHost ? reply({ player_id: "p", name: "Ann", host: true }) : reply({ detail: "no" }, { status: 401 });
    if (url === "/api/v1/music/browse") return reply({ path: ".", parent: null, folders: world.subfolders.map((name) => ({ name, path: name })) });
    if (url === "/api/v1/music/folders" && method === "POST") {
      world.folders_chosen = true;
      return reply({ folder_id: 7, path: (calls.at(-1)?.body as { path: string }).path, label: "x", added_by: "Ann", created_at: "", last_scan_at: null, scan_status: "never", file_count: 0 }, { status: 201 });
    }
    if (url === "/api/v1/music/scan" && method === "POST") return reply({ job_id: "j1", state: "running", total: 4, processed: 1, counts: { added: 0, updated: 0, unchanged: 0, removed: 0 } }, { status: 202 });
    if (url === "/api/v1/music/scan/j1") return reply({ job_id: "j1", state: "done", total: 4, processed: 4, counts: { added: 4, updated: 0, unchanged: 0, removed: 0 } });
    return reply({ detail: `unexpected ${method} ${url}` }, { status: 500 });
  });
  return page;
}

const states = (page: ReturnType<typeof open>) => ["step-host", "step-music", "step-songs", "step-sing"].map((id) => page.el(id).dataset["state"]);
const shown = (page: ReturnType<typeof open>) => ["host-new", "host-signin", "music-mount", "music-pick", "songs-go"].filter((id) => !page.el(id).hidden);

test("with no host the guide leads to creating the first host", async () => {
  const page = open({ host_exists: false, signedInHost: false });
  await showGuide();
  await settle(4);
  assert.deepEqual(states(page), ["current", "todo", "todo", "todo"]);
  assert.deepEqual(shown(page), ["host-new"]);
  assert.equal(page.el("step-host").attributes["aria-current"], "step");
  assert.equal(page.el("step-music").attributes["aria-current"], undefined);
});

test("with a host but nobody signed in, it asks to sign in", async () => {
  const page = open({ signedInHost: false });
  await showGuide();
  await settle(4);
  assert.deepEqual(states(page), ["current", "todo", "todo", "todo"]);
  assert.deepEqual(shown(page), ["host-signin"]);
});

test("a signed-in host with nothing mounted is told to set MUSIC_HOST_ROOT in .env and restart", async () => {
  const page = open({ music_mounted: false });
  await showGuide();
  await settle(4);
  assert.deepEqual(states(page), ["done", "current", "todo", "todo"]);
  assert.deepEqual(shown(page), ["music-mount"]);
});

test("with music mounted the host picks a folder inside it: each subfolder, and the whole folder", async () => {
  const page = open();
  await showGuide();
  await settle(4);
  assert.deepEqual(shown(page), ["music-pick"]);
  assert.deepEqual(page.el("pick-list").children.map((li) => li.children[0]?.textContent), ["Add Invented Band", "Add Jazz"]);
  assert.equal(page.el("pick-all").textContent, "Add the whole music folder");
  assert.equal(page.el("pick-empty").hidden, true);
});

test("a mounted folder with no subfolders says it looks empty and still offers the whole folder", async () => {
  const page = open({ subfolders: [] });
  await showGuide();
  await settle(4);
  assert.equal(page.el("pick-empty").hidden, false);
  assert.match(page.el("pick-empty").textContent, /Music folder/);
  assert.match(page.el("pick-empty").textContent, /elsewhere.*MUSIC_HOST_ROOT/);
  assert.equal(page.el("pick-list").children.length, 0);
});

test("choosing a folder adds it, scans it, follows the scan, and hands over to the library", async () => {
  const page = open();
  await showGuide();
  await settle(4);
  await page.el("pick-list").children[1]?.children[0]?.fire("click");
  await settle(6);
  assert.deepEqual(calls.filter((c) => c.method === "POST").map((c) => [c.url, c.body]), [
    ["/api/v1/music/folders", { path: "Jazz" }],
    ["/api/v1/music/scan", { folder_id: 7 }],
  ]);
  assert.match(page.el("pick-status").textContent, /^Scanning: 1 of 4 files/);
  await timers.run();
  await settle(6);
  assert.deepEqual(states(page), ["done", "done", "current", "todo"]);
  assert.deepEqual(shown(page), ["songs-go"]);
  assert.match(page.el("songs-note").textContent, /Scan finished: 4 new/);
});

test("the whole music folder is added as the root", async () => {
  const page = open();
  await showGuide();
  await settle(4);
  await page.el("pick-all").fire("click");
  await settle(4);
  assert.deepEqual(calls.find((c) => c.url === "/api/v1/music/folders" && c.method === "POST")?.body, { path: "." });
});

test("a refused folder shows the server's reason and leaves the choices", async () => {
  const page = open();
  await showGuide();
  await settle(4);
  const fetchBefore = globalThis.fetch;
  setGlobal("fetch", async (url: string, init?: RequestInit) => (url === "/api/v1/music/folders" && init?.method === "POST" ? reply({ detail: "That folder is already in the list" }, { status: 409 }) : fetchBefore(url, init)));
  await page.el("pick-list").children[0]?.children[0]?.fire("click");
  await settle(4);
  assert.equal(page.el("pick-status").textContent, "That folder is already in the list");
  assert.deepEqual(shown(page), ["music-pick"]);
});

test("an existing install with folders chosen shows the last steps: songs, then the mic test and player", async () => {
  const page = open({ folders_chosen: true });
  await showGuide();
  await settle(4);
  assert.deepEqual(states(page), ["done", "done", "current", "todo"]);
  assert.deepEqual(shown(page), ["songs-go"]);
});

test("when the server cannot say, the guide says so and shows no step", async () => {
  const page = open({ firstRunStatus: 500 });
  await showGuide();
  await settle(4);
  assert.match(page.el("guide-status").textContent, /Could not read the first-run state \(500\)/);
  assert.deepEqual(shown(page), []);
});

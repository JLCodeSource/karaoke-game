// The library screen keeps the music folders in reach: the same tools as "Your music", on the same page.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { installHomePage } from "./fake-home.ts";
import { FOLDER_IDS } from "./fake-music.ts";
import { must, reply } from "./helpers.ts";

const page = installHomePage();
manualTimers();
for (const id of ["has-lyrics", "has-pitch", "select-all"]) page.el(id).checked = false;
let folders = [{ folder_id: 1, path: "Jazz", label: "Jazz", file_count: 3, scan_status: "done", last_scan_at: null }];
let reads = 0;
setGlobal("fetch", async (url: string, init?: RequestInit) => {
  if (url === "/api/v1/me") return reply({ player_id: "p", name: "Ann", host: true });
  if (url === "/api/v1/music/folders") return reply({ configured: true, folders });
  if (url === "/api/v1/music/folders/1" && init?.method === "DELETE") {
    folders = [];
    return new Response(null, { status: 204 });
  }
  if (url.startsWith("/api/v1/music/files")) {
    reads++;
    return reply({ configured: true, total: 0, files: [] });
  }
  if (url.startsWith("/api/v1/songs")) return reply([]);
  return reply({}, { status: 401 });
});

await import("../js/home-page.js");
await settle(8);

test("the library screen has the folder tools in its markup", () => {
  const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
  for (const id of FOLDER_IDS) assert.ok(html.includes(`id="${id}"`), `index.html has #${id}`);
});

test("a host removes a folder from the library screen and its files are read again", async () => {
  const rows = page.el("folder-list").children;
  assert.equal(rows.length, 1);
  const before = reads;
  await must(must(rows[0]).children.filter((c) => c.tagName === "BUTTON")[1]).fire("click");
  await settle(8);
  assert.equal(page.el("folder-list").children.length, 0);
  assert.ok(reads > before, "the files are read again");
});

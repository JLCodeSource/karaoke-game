// The folder tools on their own, as any page that has their elements runs them.
import { test } from "node:test";
import assert from "node:assert/strict";
import { installPage, setGlobal, settle } from "./fake-dom.ts";
import { FOLDER_IDS } from "./fake-music.ts";
import { must, reply } from "./helpers.ts";

const page = installPage(FOLDER_IDS, {
  "add-folder": "button",
  "rescan-all": "button",
  "browse-up": "button",
  "browse-add": "button",
  "browse-close": "button",
  "folder-list": "ul",
  "folder-signin-link": "a",
  "browse-list": "ul",
});
const jazz = { folder_id: 1, path: "Jazz", label: "Jazz", file_count: 3, scan_status: "done", last_scan_at: null };
let folders = [jazz];
setGlobal("fetch", async (url: string, init?: RequestInit) => {
  if (url === "/api/v1/me") return reply({ player_id: "p", name: "Ann", host: true });
  if (url === "/api/v1/music/folders") return reply({ configured: true, folders });
  if (url === "/api/v1/music/folders/1" && init?.method === "DELETE") {
    folders = [];
    return new Response(null, { status: 204 });
  }
  return reply({ detail: `unexpected ${url}` }, { status: 500 });
});

const { showFolders } = await import("../js/home-folders.js");
let changes = 0;
showFolders(() => void changes++);
await settle(6);

test("a host sees the folders, and removing one tells the page its files changed", async () => {
  const rows = () => page.el("folder-list").children;
  assert.equal(rows().length, 1);
  assert.equal(page.el("folder-tools").hidden, false);
  const buttons = must(rows()[0]).children.filter((c) => c.tagName === "BUTTON");
  assert.deepEqual(buttons.map((b) => b.textContent), ["Rescan", "Remove"]);
  assert.equal(changes, 0);
  await must(buttons[1]).fire("click");
  await settle(6);
  assert.equal(rows().length, 0);
  assert.equal(changes, 1);
});

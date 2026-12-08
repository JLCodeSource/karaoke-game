// The "Your music" page's folders for anyone who is not a host: the list is there, the tools to change it are not.
import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { installMusicPage } from "./fake-music.ts";
import { memoryStorage, reply } from "./helpers.ts";

const page = installMusicPage();
setGlobal("sessionStorage", memoryStorage({}));
const folder = { folder_id: 1, path: "Jazz", label: "Jazz", added_by: "Ann", created_at: "2026-12-06T10:00:00+00:00", last_scan_at: null, scan_status: "never", file_count: 0 };
setGlobal("fetch", async (url: string) => {
  if (url === "/api/v1/me") return reply({ detail: "Not signed in" }, { status: 401 });
  if (url === "/api/v1/first-run") return reply({ host_exists: true, music_mounted: true, folders_chosen: true });
  if (url === "/api/v1/music/folders") return reply({ configured: true, folders: [folder] });
  return reply({ configured: true, total: 0, files: [] });
});

await import("../js/music-page.js");
await settle(6);

test("the folders are listed in words, with no buttons and no tools", () => {
  const [item] = page.el("folder-list").children;
  assert.equal(item?.textContent, "Jazz: not scanned yet");
  assert.equal(item?.children.filter((c) => c.tagName === "BUTTON").length, 0);
  assert.equal(page.el("folder-tools").hidden, true);
  assert.equal(page.el("browser").hidden, true);
});

test("the section says choosing folders needs a host, and links to the account page", () => {
  assert.equal(page.el("folder-signin").hidden, false);
  assert.match(page.el("folder-signin-text").textContent, /sign in as a host/);
  assert.equal(page.el("folder-signin-link").href, "account.html");
  assert.equal(page.el("folder-signin-link").textContent, "Sign in as a host");
});

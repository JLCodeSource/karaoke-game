// The "Your music" page with no music folder mounted: nothing to sign in for, so no notice about it.
import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { installMusicPage } from "./fake-music.ts";
import { memoryStorage, reply } from "./helpers.ts";

const page = installMusicPage();
setGlobal("sessionStorage", memoryStorage({}));
setGlobal("fetch", async (url: string) => {
  if (url === "/api/v1/me") return reply({ detail: "Not signed in" }, { status: 401 });
  if (url === "/api/v1/music/folders") return reply({ configured: false, folders: [] });
  return reply({ configured: false, total: 0, files: [] });
});

await import("../js/music-page.js");
await settle(6);

test("without a mounted music folder there is no sign-in notice", () => {
  assert.equal(page.el("folder-signin").hidden, true);
});

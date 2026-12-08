// The "Your music" page's folders when nobody is a host yet: the notice sends the visitor to the setup guide.
import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { answerAsVisitor, installMusicPage } from "./fake-music.ts";
import { memoryStorage } from "./helpers.ts";

const page = installMusicPage();
setGlobal("sessionStorage", memoryStorage({}));
answerAsVisitor({ configured: true, folders: [] }, { host_exists: false, music_mounted: true, folders_chosen: false });

await import("../js/music-page.js");
await settle(6);

test("with no host yet the notice leads to the setup guide", () => {
  assert.equal(page.el("folder-signin").hidden, false);
  assert.match(page.el("folder-signin-text").textContent, /Nobody is a host yet/);
  assert.equal(page.el("folder-signin-link").href, "welcome.html");
});

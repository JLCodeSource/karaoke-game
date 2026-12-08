// The "Your music" page with no music folder mounted: nothing to sign in for, so no notice about it.
import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { answerAsVisitor, installMusicPage } from "./fake-music.ts";
import { memoryStorage } from "./helpers.ts";

const page = installMusicPage();
setGlobal("sessionStorage", memoryStorage({}));
answerAsVisitor({ configured: false, folders: [] });

await import("../js/music-page.js");
await settle(6);

test("without a mounted music folder there is no sign-in notice", () => {
  assert.equal(page.el("folder-signin").hidden, true);
});

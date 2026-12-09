// The guide page's entry: it draws the guide as soon as it loads.
import { test } from "node:test";
import assert from "node:assert/strict";
import { installPage, setGlobal, settle } from "./fake-dom.ts";
import { reply } from "./helpers.ts";

const IDS = [
  "guide-status", "step-host", "step-music", "step-songs", "step-sing",
  "host-new", "host-signin", "music-mount", "music-pick", "songs-go", "pick-list", "pick-all", "pick-empty", "pick-status", "songs-note",
];
const page = installPage(IDS, { "pick-list": "ul", "pick-all": "button" });
setGlobal("fetch", async (url: string) => (url === "/api/v1/first-run" ? reply({ host_exists: false, music_mounted: false, folders_chosen: false }) : reply({}, { status: 401 })));

await import("../js/welcome-page.js");
await settle(6);

test("opening the guide page draws the first step", () => {
  assert.equal(page.el("step-host").dataset["state"], "current");
  assert.equal(page.el("host-new").hidden, false);
});

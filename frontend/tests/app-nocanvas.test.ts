// Characterisation: a browser that cannot draw the roll.
import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";
import { installPlayer } from "./player-page.ts";

const { page } = installPlayer("?mock=1");
page.el("roll").context = null;
setGlobal("navigator", {});
setGlobal("fetch", fetchStub(() => reply({}, { status: 404 })));
await import("../js/app.js");
await settle();

test("without a 2D canvas the page says so instead of starting", () => {
  assert.equal(page.el("status").textContent, "This browser cannot draw the roll (no 2D canvas).");
  assert.equal(page.el("play").onclick, null, "no controls were wired");
});

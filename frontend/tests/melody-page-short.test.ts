// karaoke-frontend-melody-range-label: the position label never runs past the end of the song.
import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { melodyWorld } from "./fake-melody.ts";
import { reply } from "./helpers.ts";

const { page } = melodyWorld({ search: "?id=s" });
const original = [{ pitch: 60, start: 6, duration: 2 }];
setGlobal("fetch", async (url: string) => (url === "/songs/s" ? reply({ title: "Brief" }) : reply({ original, edited: null })));
await import("../js/melody-page.js");
await settle(10);

test("a song shorter than the view reads up to its own end, not the view's", () => {
  assert.equal(page.el("where").textContent, "0.0-8.0 s of 8 s");
});

import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { melodyWorld } from "./fake-melody.ts";
import { reply } from "./helpers.ts";

const { page } = melodyWorld({ search: "?id=s" });
setGlobal("fetch", async (url: string) => (url === "/songs/s" ? reply({}, { status: 404 }) : reply({ original: [], edited: null })));
await import("../js/melody-page.js");
await settle(10);

test("a song the server does not have shows why the page could not load", () => {
  assert.equal(page.el("status").textContent, "Could not load the song: song: 404");
});

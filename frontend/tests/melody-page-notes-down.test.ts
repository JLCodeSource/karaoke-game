import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { melodyWorld } from "./fake-melody.ts";
import { reply } from "./helpers.ts";

const { page } = melodyWorld({ search: "?id=s" });
setGlobal("fetch", async (url: string) => (url === "/songs/s" ? reply({ title: "T" }) : reply({}, { status: 500 })));
await import("../js/melody-page.js");
await settle(10);

test("when the notes cannot be fetched the page says which request failed", () => {
  assert.equal(page.el("status").textContent, "Could not load the song: notes: 500");
});

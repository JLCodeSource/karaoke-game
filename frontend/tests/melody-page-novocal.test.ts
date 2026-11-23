import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { melodyWorld } from "./fake-melody.ts";
import { reply } from "./helpers.ts";

const { page } = melodyWorld({ search: "?id=s", dpr: 0 });
const edited = [{ pitch: 60, start: 0, duration: 1 }];
setGlobal("fetch", async (url: string) => (url === "/songs/s" ? reply({ title: "Solo" }) : reply({ original: [], edited })));
await import("../js/melody-page.js");
await settle(10);

test("a song with no vocal track and no artist still opens, with saved corrections and a 1x canvas", () => {
  assert.equal(page.el("title").textContent, "Solo");
  assert.equal(page.el("status").textContent, "This song has no separate vocal track, so there is nothing to check the notes against.");
  assert.equal(page.el("revert").hidden, false);
  assert.equal(page.el("api-key").value, "");
  assert.equal(page.el("roll").width, 600);
  assert.equal(page.el("vocal").src, "");
  assert.equal(page.el("next-suspect").textContent, "No suspects");
  assert.equal(page.el("where").textContent, "0.0-12.0 s of 1 s");
});

import { test } from "node:test";
import assert from "node:assert/strict";
import { settle } from "./fake-dom.ts";
import { melodyWorld } from "./fake-melody.ts";

const { page, resize } = melodyWorld({ search: "" });
await import("../js/melody-page.js");
await settle();

test("opened without a song id it says how to open it, and nothing else is wired up to a song", async () => {
  assert.equal(page.el("status").textContent, "Open this page from a song (melody.html?id=...).");
  const event = await page.el("roll").fire("keydown", { key: "ArrowUp" }); // no notes yet: ignored
  assert.equal(event.defaultPrevented, false);
  await assert.rejects(page.el("roll").fire("click", { clientX: 1, clientY: 1 }), /The notes have not loaded yet/);
  await assert.rejects(page.el("up").fire("click"), /The notes have not loaded yet/);
  await page.el("next-suspect").fire("click").catch(() => {});
  assert.equal(resize.length, 1);
});

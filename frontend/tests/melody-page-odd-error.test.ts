import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { melodyWorld } from "./fake-melody.ts";

const { page } = melodyWorld({ search: "?id=s" });
setGlobal("fetch", () => Promise.reject("offline"));
await import("../js/melody-page.js");
await settle(10);

test("a failure that is not an Error is shown as text", () => {
  assert.equal(page.el("status").textContent, "Could not load the song: offline");
});

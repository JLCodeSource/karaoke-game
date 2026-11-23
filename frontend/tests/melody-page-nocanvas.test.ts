import { test } from "node:test";
import assert from "node:assert/strict";
import { melodyWorld } from "./fake-melody.ts";

melodyWorld({ context: false });

test("a browser with no 2D canvas stops the page with a clear error", async () => {
  await assert.rejects(import("../js/melody-page.js"), /no 2D canvas/);
});

import { test } from "node:test";
import assert from "node:assert/strict";
import { GRID, MARGIN, MAX_WIDTH, MIN_WIDTH, movePanel, panelKey, panelStore, resizePanel, snapPanel } from "../js/panel-layout.js";
import { memoryStorage } from "./helpers.ts";

const RATIO = 0.75 * (16 / 9); // a 4:3 box in a 16:9 area: height = width * RATIO

test("a place snaps to the grid", () => {
  assert.deepEqual(snapPanel({ x: 13.1, y: 7.9, w: 21 }, RATIO), { x: 14, y: 8, w: 22 });
});

test("moving keeps the whole panel inside the margins", () => {
  const p = { x: 10, y: 10, w: 20 };
  assert.deepEqual(movePanel(p, 4, 6, RATIO), { x: 14, y: 16, w: 20 });
  assert.deepEqual(movePanel(p, -50, -50, RATIO), { x: MARGIN, y: MARGIN, w: 20 });
  const far = movePanel(p, 500, 500, RATIO);
  assert.equal(far.x, 100 - MARGIN - 20);
  assert.ok(far.y + 20 * RATIO <= 100 - MARGIN + 1e-9, "the bottom edge is inside");
  assert.ok(far.y % GRID === 0 || far.y + 20 * RATIO > 100 - MARGIN - GRID, "on the grid, or held by the margin");
});

test("resizing snaps, stays between the limits, and cannot push the panel out", () => {
  assert.deepEqual(resizePanel({ x: 10, y: 10, w: 20 }, 6, RATIO), { x: 10, y: 10, w: 26 });
  assert.equal(resizePanel({ x: 10, y: 10, w: 20 }, -50, RATIO).w, MIN_WIDTH);
  assert.equal(resizePanel({ x: 10, y: 10, w: 20 }, 500, RATIO).w <= MAX_WIDTH, true);
  const edge = resizePanel({ x: 70, y: 10, w: 20 }, 30, RATIO);
  assert.ok(edge.x + edge.w <= 100 - MARGIN, "the right edge is inside");
});

test("the arrow keys move a panel by a step, and shift resizes it; other keys do nothing", () => {
  const p = { x: 10, y: 10, w: 20 };
  assert.deepEqual(panelKey(p, "ArrowRight", false, RATIO), { x: 10 + GRID, y: 10, w: 20 });
  assert.deepEqual(panelKey(p, "ArrowUp", false, RATIO), { x: 10, y: 10 - GRID, w: 20 });
  assert.deepEqual(panelKey(p, "ArrowRight", true, RATIO), { x: 10, y: 10, w: 20 + GRID });
  assert.equal(panelKey(p, "a", false, RATIO), null);
});

test("the place is remembered per key, and rubbish or missing storage means none", () => {
  const storage = memoryStorage();
  const store = panelStore("tv.video", storage);
  assert.equal(store.read(), null);
  store.write({ x: 4, y: 6, w: 24 });
  assert.deepEqual(panelStore("tv.video", storage).read(), { x: 4, y: 6, w: 24 });
  assert.equal(panelStore("other", storage).read(), null);
  store.write(null);
  assert.equal(store.read(), null);
  storage.setItem("tv.video", "{\"x\":\"no\"}");
  assert.equal(store.read(), null);
  assert.equal(panelStore("k", undefined).read(), null);
  const broken = { getItem: () => { throw new Error("denied"); }, setItem: () => { throw new Error("denied"); }, removeItem: () => { throw new Error("denied"); } };
  assert.equal(panelStore("k", broken).read(), null);
  panelStore("k", broken).write({ x: 1, y: 1, w: 10 });
});

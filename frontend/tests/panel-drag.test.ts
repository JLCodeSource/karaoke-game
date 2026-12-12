// A movable panel follows the pointer and the arrow keys, keeps its place, and can be put back.
import { test } from "node:test";
import assert from "node:assert/strict";
import { FakeElement } from "./fake-dom.ts";
import { memoryStorage } from "./helpers.ts";
import { movablePanel, type PanelElement } from "../js/panel-drag.js";
import { panelStore, type Panel } from "../js/panel-layout.js";

const AREA = { left: 100, top: 50, width: 1000, height: 500 }; // pixels; 1% is 10 px across and 5 px down
const SHAPE = 0.75;
type Fields = NonNullable<Parameters<FakeElement["fire"]>[1]>;

function setup(saved: Panel | null = null) {
  const box = new FakeElement("div"), grip = new FakeElement("span");
  const storage = memoryStorage();
  const store = panelStore("panel", storage);
  if (saved) store.write(saved);
  let place: Panel = saved ?? { x: 2, y: 2, w: 20 };
  const shown: (Panel | null)[] = [];
  const panel = movablePanel({
    box: box as unknown as PanelElement,
    grip: grip as unknown as PanelElement,
    store,
    shape: SHAPE,
    view: { area: () => AREA, place: () => place, show: (p) => { shown.push(p); if (p) place = p; } },
  });
  const at = (clientX: number, clientY: number): Fields => ({ clientX, clientY, key: "", shiftKey: false, pointerId: 1 }) as unknown as Fields;
  return { box, grip, store, panel, shown, at, now: () => place };
}

test("dragging the panel moves it by the pointer, on the grid, and keeps the place when let go", async () => {
  const { box, store, shown, at, now } = setup();
  await box.fire("pointerdown", at(300, 100));
  await box.fire("pointermove", at(400, 150)); // 100 px right = 10%, 50 px down = 10%
  assert.deepEqual(now(), { x: 12, y: 12, w: 20 });
  assert.equal(store.read(), null, "not kept until let go");
  await box.fire("pointerup", at(400, 150));
  assert.deepEqual(store.read(), { x: 12, y: 12, w: 20 });
  await box.fire("pointermove", at(900, 900));
  assert.deepEqual(now(), { x: 12, y: 12, w: 20 }, "a pointer that is not down moves nothing");
  assert.ok(shown.length >= 1);
});

test("dragging stops at the margins", async () => {
  const { box, at, now } = setup({ x: 10, y: 10, w: 20 });
  await box.fire("pointerdown", at(300, 100));
  await box.fire("pointermove", at(-5000, -5000));
  assert.deepEqual(now(), { x: 2, y: 2, w: 20 });
});

test("dragging the corner resizes", async () => {
  const { grip, store, at, now } = setup();
  await grip.fire("pointerdown", at(500, 100));
  await grip.fire("pointermove", at(600, 100)); // 10% wider
  await grip.fire("pointerup", at(600, 100));
  assert.deepEqual(now(), { x: 2, y: 2, w: 30 });
  assert.deepEqual(store.read(), { x: 2, y: 2, w: 30 });
});

test("the arrow keys move it a step, shift resizes, and the key is not passed on to the page", async () => {
  const { box, store, at, now } = setup();
  const right = await box.fire("keydown", { ...at(0, 0), key: "ArrowRight" } as Fields);
  assert.deepEqual(now(), { x: 4, y: 2, w: 20 });
  assert.equal(right.defaultPrevented, true);
  assert.equal(right.propagationStopped, true);
  assert.deepEqual(store.read(), { x: 4, y: 2, w: 20 });
  await box.fire("keydown", { ...at(0, 0), key: "ArrowDown", shiftKey: true } as Fields);
  assert.equal(now().w, 22);
  const other = await box.fire("keydown", { ...at(0, 0), key: "a" } as Fields);
  assert.equal(other.defaultPrevented, false);
});

test("a saved place is shown at once, and reset forgets it", () => {
  const { store, shown, panel } = setup({ x: 30, y: 10, w: 24 });
  assert.deepEqual(shown, [{ x: 30, y: 10, w: 24 }]);
  panel.reset();
  assert.equal(store.read(), null);
  assert.equal(shown.at(-1), null);
});

test("the panel says it is ready once its handlers are on, so a page (or a test) knows a drag will work", () => {
  const { box } = setup();
  assert.equal(box.dataset["panelsReady"], "true");
});

// The panel's page side: percentages of the area in, inline style out.
import { test } from "node:test";
import assert from "node:assert/strict";
import { FakeElement } from "./fake-dom.ts";
import { elementPanelView, type ViewElement } from "../js/panel-view.js";

const rect = (left: number, top: number, width: number, height: number) => () => ({ left, top, width, height });

function setup() {
  const area = new FakeElement("div"), box = new FakeElement("div");
  Object.assign(area, { getBoundingClientRect: rect(100, 50, 1000, 500) });
  Object.assign(box, { getBoundingClientRect: rect(300, 100, 200, 150) });
  return { box, view: elementPanelView(box as unknown as ViewElement, area as unknown as ViewElement) };
}

test("the area is its rectangle, and the panel's place is a percentage of it", () => {
  const { view } = setup();
  assert.deepEqual(view.area(), { left: 100, top: 50, width: 1000, height: 500 });
  assert.deepEqual(view.place(), { x: 20, y: 10, w: 20 });
});

test("showing a place sets the panel's left, top and width in percent and marks it placed; null puts the page's style back", () => {
  const { box, view } = setup();
  view.show({ x: 12, y: 8, w: 24 });
  assert.deepEqual([box.style["left"], box.style["top"], box.style["width"]], ["12%", "8%", "24%"]);
  assert.equal(box.classList.contains("placed"), true);
  view.show(null);
  assert.deepEqual([box.style["left"], box.style["top"], box.style["width"]], ["", "", ""]);
  assert.equal(box.classList.contains("placed"), false);
});

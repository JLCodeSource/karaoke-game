import { test } from "node:test";
import assert from "node:assert/strict";
import { SCENES, drawBackdrop, sceneLayers, type Layer } from "../js/backdrop.js";

const W = 800;
const H = 260;
const PX_PER_SEC = 120;

/** The rects one call of drawBackdrop fills, as [x, y, w, h], with the colour each was filled in. */
function drawn(layers: readonly Layer[], t: number, still = false): { color: string; rect: number[] }[] {
  const out: { color: string; rect: number[] }[] = [];
  let color = "";
  const ctx = {
    set fillStyle(v: string) {
      color = v;
    },
    get fillStyle() {
      return color;
    },
    fillRect: (...rect: number[]) => void out.push({ color, rect }),
  };
  drawBackdrop(ctx, layers, t, { width: W, pxPerSec: PX_PER_SEC, still });
  return out;
}

test("the plain roll has no scene behind it", () => {
  assert.deepEqual(sceneLayers("none", W, H), []);
  assert.deepEqual(drawn([], 3), []);
});

test("every scene has layers, far ones slower than near ones, and none faster than the notes", () => {
  const scenes = SCENES.filter((s) => s.id !== "none");
  assert.ok(scenes.length >= 3, "a few scenes to pick from");
  for (const { id } of scenes) {
    const layers = sceneLayers(id, W, H);
    assert.ok(layers.length >= 2, `${id} is layered`);
    const speeds = layers.map((l) => l.speed);
    assert.deepEqual([...speeds].sort((a, b) => a - b), speeds, `${id}: far layers first, slowest`);
    assert.equal(new Set(speeds).size, speeds.length, `${id}: each layer its own speed`);
    assert.ok(speeds.every((s) => s > 0 && s < 1), `${id}: slower than the notes`);
    for (const layer of layers) {
      assert.ok(layer.blocks.length > 0);
      assert.ok(layer.blocks.every((b) => b.x >= 0 && b.x < W && b.y >= 0 && b.y + b.h <= H && b.w > 0 && b.h > 0), `${id}: blocks inside the stage`);
    }
  }
});

test("a scene is the same every time it is made, so it does not flicker on a resize back", () => {
  assert.deepEqual(sceneLayers("stars", W, H), sceneLayers("stars", W, H));
});

test("each layer moves left with the song at its own speed", () => {
  const [far, near] = sceneLayers("hills", W, H);
  assert.ok(far && near);
  const firstX = (layer: Layer, t: number): number => drawn([{ ...layer, blocks: [layer.blocks[0]!] }], t)[0]!.rect[0]!;
  const start = firstX(far, 0);
  assert.equal(firstX(far, 0.5), start - far.speed * PX_PER_SEC * 0.5);
  assert.equal(firstX(near, 0.5), firstX(near, 0) - near.speed * PX_PER_SEC * 0.5);
});

test("a layer wraps round, so the stage never runs out of scene", () => {
  const layers = sceneLayers("skyline", W, H);
  const late = drawn(layers, 600);
  for (const layer of layers) {
    const mine = late.filter((d) => d.color === layer.color);
    assert.ok(mine.length >= layer.blocks.length, "every block is still drawn");
    assert.ok(mine.every((d) => d.rect[0]! + d.rect[2]! > 0 && d.rect[0]! < W), "only blocks on the stage are drawn");
  }
});

test("held still (reduced motion), the scene stays where it starts", () => {
  const layers = sceneLayers("skyline", W, H);
  assert.deepEqual(drawn(layers, 42, true), drawn(layers, 0));
});

test("a frame of any scene costs a bounded number of plain rect fills", () => {
  for (const { id } of SCENES) assert.ok(drawn(sceneLayers(id, W, H), 7.3).length <= 160, `${id} draws cheaply`);
});

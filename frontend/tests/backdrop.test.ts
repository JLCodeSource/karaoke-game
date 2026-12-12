import { test } from "node:test";
import assert from "node:assert/strict";
import { DEFAULT_SCENE, SCENES, SCENE_TOKENS, drawBackdrop, loadScene, saveScene, sceneColors, sceneLayers, type Layer } from "../js/backdrop.js";
import { memoryStorage, storageWith, readCss } from "./helpers.ts";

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

/** The dark theme's colour tokens in tokens.css (the roll is dark in both themes), read once. */
const DARK_TOKENS: ReadonlyMap<string, string> = (() => {
  const css = readCss("tokens");
  const start = css.indexOf(":root");
  const root = css.slice(start, css.indexOf("}", start));
  const set = new Map([...root.matchAll(/(--[\w-]+):\s*(#[0-9a-f]{6}\b|var\(--[\w-]+\))/gi)].map(([, name, value]) => [name!, value!]));
  // a token set to another token (--note-selected: var(--accent)) takes that token's colour
  return new Map([...set].map(([name, value]) => [name, set.get(/^var\((--[\w-]+)\)$/.exec(value)?.[1] ?? "") ?? value]));
})();
const darkToken = (name: string): string | undefined => DARK_TOKENS.get(name);

/** WCAG contrast ratio of two #rrggbb colours. */
function contrast(a: string, b: string): number {
  const luminance = (hex: string): number => {
    const [r, g, bl] = [1, 3, 5].map((i) => {
      const c = parseInt(hex.slice(i, i + 2), 16) / 255;
      return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r! + 0.7152 * g! + 0.0722 * bl!;
  };
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi! + 0.05) / (lo! + 0.05);
}

test("the scene colours are design tokens, and the notes stand out against every one", () => {
  const names = Object.values(SCENE_TOKENS);
  assert.ok(names.length >= 2);
  for (const name of names) {
    const value = darkToken(name);
    assert.ok(value, `tokens.css defines ${name}`);
    for (const mark of ["--note", "--note-selected"]) {
      const ratio = contrast(darkToken(mark)!, value);
      assert.ok(ratio >= 3, `${mark} on ${name}: ${ratio.toFixed(2)}:1, needs 3:1`);
    }
  }
});

test("a scene is painted in the colours the page's tokens give", () => {
  const colors = sceneColors((name) => `colour of ${name}`);
  const painted = new Set(SCENES.flatMap(({ id }) => sceneLayers(id, W, H, colors).map((l) => l.color)));
  assert.deepEqual([...painted].sort(), Object.values(SCENE_TOKENS).map((name) => `colour of ${name}`).sort());
});

test("a token the page cannot read falls back to the scene's own colour", () => {
  const colors = sceneColors(() => "  ");
  assert.ok(Object.values(colors).every((c) => /^#[0-9a-f]{6}$/i.test(c)));
});

test("the chosen scene is kept per browser; with none chosen, or one that is gone, the city is shown", () => {
  const storage = memoryStorage();
  assert.equal(loadScene(storage), DEFAULT_SCENE);
  assert.equal(DEFAULT_SCENE, "skyline", "a drawn scene, not the plain roll");
  saveScene("none", storage);
  assert.equal(loadScene(storage), "none", "a singer who chose Plain keeps it");
  saveScene("hills", storage);
  assert.equal(loadScene(storage), "hills");
  assert.equal(loadScene(memoryStorage({ "karaoke.backdrop": "volcano" })), DEFAULT_SCENE);
});

test("with storage blocked the default scene is shown and a choice lasts only for the page", () => {
  const blocked = storageWith({
    getItem: () => {
      throw new Error("SecurityError");
    },
    setItem: () => {
      throw new Error("QuotaExceededError");
    },
  });
  assert.equal(loadScene(blocked), DEFAULT_SCENE);
  assert.doesNotThrow(() => saveScene("stars", blocked));
});

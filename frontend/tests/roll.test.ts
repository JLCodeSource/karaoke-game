import { test } from "node:test";
import assert from "node:assert/strict";
import { TRAIL_COLORS, pitchRange, visibleNotes, noteRect, pitchName, drawRoll } from "../js/roll.js";
import type { Layer } from "../js/backdrop.js";

const notes = [{ pitch: 60, start: 0, duration: 1 }, { pitch: 72, start: 10, duration: 1 }, { pitch: 64, start: 100, duration: 1 }];

test("pitchRange pads and has a minimum span", () => {
  assert.deepEqual(pitchRange(notes, 2), { lo: 58, hi: 74 });
  assert.deepEqual(pitchRange([{ pitch: 60, start: 0, duration: 1 }], 0), { lo: 60, hi: 72 });
  assert.deepEqual(pitchRange([]), { lo: 48, hi: 72 });
});
test("visibleNotes window around playhead", () => {
  const v = visibleNotes(notes, 10, 1000, { pxPerSec: 100, playheadFrac: 0.25 });
  assert.deepEqual(v.map((n) => n.pitch), [72]);
});
test("noteRect: note at t sits on the playhead; higher pitch is higher", () => {
  const g = { width: 1000, height: 250, lo: 60, hi: 84, pxPerSec: 100, playheadFrac: 0.25 };
  const a = noteRect({ pitch: 60, start: 5, duration: 1 }, 5, g);
  const b = noteRect({ pitch: 72, start: 5, duration: 1 }, 5, g);
  assert.equal(a.x, 250);
  assert.equal(a.w, 100);
  assert.ok(b.y < a.y);
  assert.ok(noteRect({ pitch: 60, start: 6, duration: 1 }, 5, g).x > a.x);
});
test("pitchName", () => {
  assert.equal(pitchName(60), "C4");
  assert.equal(pitchName(69), "A4");
});
test("drawRoll paints the active note differently and the playhead", () => {
  const calls: unknown[][] = [];
  const ctx = {
    set fillStyle(v: string) {
      calls.push(["style", v]);
    },
    fillRect: (...a: number[]) => calls.push(["rect", ...a]),
    fillText() {},
    font: "",
  } as unknown as CanvasRenderingContext2D;
  drawRoll(ctx, [{ pitch: 60, start: 0, duration: 2 }], 1, { width: 400, height: 100, colors: { active: "ACTIVE", note: "NOTE" } });
  assert.ok(calls.some((c) => c[0] === "style" && c[1] === "ACTIVE"));
  assert.ok(!calls.some((c) => c[0] === "style" && c[1] === "NOTE"));
});

/** A 2D context stand-in that records fillStyle assignments and method calls. */
function recordingContext(): { ctx: CanvasRenderingContext2D; log: { fills: string[]; calls: unknown[][] } } {
  const log: { fills: string[]; calls: unknown[][] } = { fills: [], calls: [] };
  const ctx: Record<string, unknown> = {};
  Object.defineProperty(ctx, "fillStyle", {
    set: (v: string) => void log.fills.push(v),
    get: () => log.fills.at(-1),
  });
  for (const m of ["fillRect", "fillText", "beginPath", "arc", "fill", "setTransform"]) ctx[m] = (...a: unknown[]) => log.calls.push([m, ...a]);
  return { ctx: ctx as unknown as CanvasRenderingContext2D, log };
}

test("drawRoll colours graded notes and draws the singer marker", () => {
  const { ctx, log } = recordingContext();
  drawRoll(ctx, [{ pitch: 60, start: 0, duration: 1 }], 0.5, { width: 400, height: 100, grades: ["perfect"], singer: { midi: 60.4 } });
  assert.ok(log.fills.includes("#34d399"), "perfect note is green");
  assert.ok(log.calls.some((c) => c[0] === "arc"), "singer dot drawn");
});

test("drawRoll draws no singer marker without a pitch", () => {
  const { ctx, log } = recordingContext();
  drawRoll(ctx, [{ pitch: 60, start: 0, duration: 1 }], 0.5, { width: 400, height: 100, singer: { midi: null } });
  assert.equal(log.calls.some((c) => c[0] === "arc"), false);
  assert.ok(log.calls.some((c) => c[0] === "fillRect"));
});

test("drawRoll draws the singer's trail as lines in their status colours", () => {
  const strokes: string[] = [];
  let current = "";
  const ctx = {
    fillRect() {}, fillText() {}, beginPath() {}, arc() {}, fill() {}, moveTo() {}, lineTo() {},
    set strokeStyle(v: string) { current = v; },
    get strokeStyle(): string { return current; },
    stroke() { strokes.push(current); },
  } as unknown as CanvasRenderingContext2D;
  const trail = [{ status: "hit", points: [{ x: 1, y: 1 }, { x: 2, y: 2 }] }, { status: "off", points: [{ x: 3, y: 3 }] }];
  drawRoll(ctx, notes, 0, { width: 100, height: 100, trail });
  assert.deepEqual(strokes.slice(-2), [TRAIL_COLORS.hit, TRAIL_COLORS.off], "coloured lines over the outlines");
  assert.equal(strokes.length, 4);
});

test("a scene is painted over the background and under the notes, moving with the song", () => {
  const layers: Layer[] = [{ speed: 0.5, color: "SCENE", blocks: [{ x: 100, y: 10, w: 50, h: 20 }] }];
  const at = (t: number, still = false): { fills: string[]; calls: unknown[][] } => {
    const { ctx, log } = recordingContext();
    drawRoll(ctx, [{ pitch: 60, start: t, duration: 1 }], t, { width: 400, height: 100, pxPerSec: 100, colors: { bg: "BG", note: "NOTE", active: "NOTE" }, scene: { layers, still } });
    return log;
  };
  const { fills, calls } = at(0);
  assert.ok(fills.indexOf("BG") < fills.indexOf("SCENE"), "over the background");
  assert.ok(fills.indexOf("SCENE") >= 0 && fills.indexOf("SCENE") < fills.indexOf("NOTE"), "under the notes");
  assert.deepEqual(calls.filter((c) => c[0] === "fillRect")[1], ["fillRect", 100, 10, 50, 20]);
  assert.deepEqual(at(2).calls.filter((c) => c[0] === "fillRect")[1], ["fillRect", 0, 10, 50, 20], "half the notes' 100 px/s for 2 s");
  assert.deepEqual(at(2, true).calls.filter((c) => c[0] === "fillRect")[1], ["fillRect", 100, 10, 50, 20], "held still");
});

test("with no scene the roll is painted as before", () => {
  const { ctx, log } = recordingContext();
  drawRoll(ctx, [], 0, { width: 400, height: 100, colors: { bg: "BG" }, scene: null });
  const { ctx: plainCtx, log: plain } = recordingContext();
  drawRoll(plainCtx, [], 0, { width: 400, height: 100, colors: { bg: "BG" } });
  assert.deepEqual(log, plain);
});

test("drawRoll draws another singer's line and dot in their own colour", () => {
  const drawn: string[] = [];
  let stroke = "";
  let fill = "";
  const ctx = {
    set strokeStyle(v: string) {
      stroke = v;
    },
    set fillStyle(v: string) {
      fill = v;
    },
    stroke: () => drawn.push(`line ${stroke}`),
    fill: () => drawn.push(`dot ${fill}`),
    fillRect() {},
    fillText() {},
    beginPath() {},
    moveTo() {},
    lineTo() {},
    arc() {},
    font: "",
  } as unknown as CanvasRenderingContext2D;
  const trail = [{ status: "hit", points: [{ x: 1, y: 1 }, { x: 2, y: 2 }] }];
  drawRoll(ctx, notes, 0, { width: 100, height: 100, colors: { other: "OTHER" }, others: [{ midi: 62, trail }] });
  assert.ok(drawn.includes("line OTHER"), drawn.join());
  assert.ok(drawn.includes("dot OTHER"), drawn.join());
});

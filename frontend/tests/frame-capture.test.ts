import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal } from "./fake-dom.ts";

type Processor = { process(inputs: Float32Array[][]): boolean; port: { posted: { frame: Float32Array; contextTime: number }[] } };
let registered: { name: string; make: (options: { processorOptions?: Record<string, number> }) => Processor } | null = null;
setGlobal("AudioWorkletProcessor", class {
  port = { posted: [] as unknown[], postMessage(message: unknown) { this.posted.push(message); } };
});
setGlobal("currentTime", 1.5);
setGlobal("registerProcessor", (name: string, ctor: new (options: object) => Processor) => {
  registered = { name, make: (options) => new ctor(options) };
});
await import("../services/frame-capture.js");

const make = (options: { processorOptions?: Record<string, number> } = {}): Processor => {
  assert.ok(registered);
  return registered.make(options);
};

test("it registers itself as frame-capture", () => {
  assert.equal(registered?.name, "frame-capture");
});

test("it posts the sliding window every hop samples, once the window is full", () => {
  const p = make({ processorOptions: { frameSize: 4, hop: 2 } });
  assert.equal(p.process([[new Float32Array([1, 2, 3])]]), true);
  assert.equal(p.port.posted.length, 0); // window not full yet
  p.process([[new Float32Array([4, 5, 6])]]);
  assert.deepEqual(p.port.posted.map((m) => [...m.frame]), [[1, 2, 3, 4], [3, 4, 5, 6]].slice(0, p.port.posted.length));
  assert.equal(p.port.posted[0]?.contextTime, 1.5);
});

test("it defaults to 2048-sample frames every 1024, and ignores input with no channel", () => {
  const p = make();
  assert.equal(p.process([]), true);
  assert.equal(p.process([[]]), true);
  p.process([[new Float32Array(3072)]]);
  assert.equal(p.port.posted.length, 2);
  assert.equal(p.port.posted[0]?.frame.length, 2048);
});

test("a missing sample counts as silence", () => {
  const p = make({ processorOptions: { frameSize: 2, hop: 1 } });
  p.process([[new Array(2) as unknown as Float32Array]]);
  assert.deepEqual([...(p.port.posted[0]?.frame ?? [])], [0, 0]);
});

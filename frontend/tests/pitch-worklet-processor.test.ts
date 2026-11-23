import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal } from "./fake-dom.ts";

// The module registers its AudioWorkletProcessor only inside an AudioContext: give it the globals one provides.
interface Message {
  type: string;
  [field: string]: unknown;
}
let registered: { name: string; make: (options: { processorOptions?: object }) => { process(inputs: Float32Array[][]): boolean; port: { posted: Message[] } } } | null = null;
setGlobal("AudioWorkletProcessor", class {
  port = { posted: [] as unknown[], postMessage(m: unknown) { this.posted.push(m); } };
});
setGlobal("sampleRate", 48000);
setGlobal("currentFrame", 1000);
setGlobal("registerProcessor", (name: string, ctor: new (options: object) => never) => {
  registered = { name, make: (options) => new ctor(options) };
});
const { PitchTracker, SETTINGS } = await import("../services/pitch-worklet.js");

const sine = (hz: number, rate: number, n: number): Float32Array => Float32Array.from({ length: n }, (_, i) => 0.5 * Math.sin((2 * Math.PI * hz * i) / rate));

test("it registers as pitch-worklet and greets with its delay and rate", () => {
  assert.equal(registered?.name, "pitch-worklet");
  const p = registered?.make({});
  const hello = p?.port.posted[0];
  assert.equal(hello?.type, "ready");
  assert.equal(typeof hello?.delaySeconds, "number");
  assert.equal(hello?.rate, 16000);
});

test("it reports each hop's pitch with the context time it was heard, and tolerates empty input", () => {
  const p = registered?.make({ processorOptions: { targetRate: 16000 } });
  assert.ok(p);
  assert.equal(p.process([]), true);
  assert.equal(p.process([[]]).valueOf(), true);
  const signal = sine(220, 48000, 48000 / 2);
  for (let i = 0; i < signal.length; i += 128) p.process([[signal.subarray(i, i + 128)]]);
  const pitches = p.port.posted.filter((m) => m.type === "pitch");
  assert.ok(pitches.length > 20);
  const last = pitches.at(-1);
  assert.ok(Math.abs(Number(last?.hz) - 220) < 2);
  // context time = (the first block's frame + samples since) / sampleRate
  assert.ok(Number(pitches[0]?.contextTime) > 1000 / 48000);
});

test("a source already at the working rate is used as it is, without decimation", () => {
  const tracker = new PitchTracker(SETTINGS.targetRate);
  assert.equal(tracker.decimator, null);
  assert.equal(tracker.factor, 1);
  const reports = tracker.push(sine(220, SETTINGS.targetRate, SETTINGS.targetRate / 2));
  assert.ok(reports.length > 10);
  assert.ok(reports.some((r) => r.hz !== null));
  const silent = new PitchTracker(SETTINGS.targetRate).push(new Float32Array(SETTINGS.targetRate / 4));
  assert.ok(silent.length > 0 && silent.every((r) => r.hz === null && r.clarity === 0));
});

import { test } from "node:test";
import assert from "node:assert/strict";
import { LEVELS, createElementMixer, createMixer, loadLevels, saveLevels } from "../js/mix.js";

function memoryStorage(initial = {}) {
  const data = new Map(Object.entries(initial));
  return { getItem: (k) => (data.has(k) ? data.get(k) : null), setItem: (k, v) => data.set(k, v), data };
}

class FakeNode {
  constructor(kind, from) {
    this.kind = kind;
    this.from = from;
    this.outputs = [];
    this.gain = { value: 1 };
  }
  connect(node) { this.outputs.push(node); return node; }
  disconnect() { this.outputs = []; }
}

class FakeContext {
  constructor() {
    this.destination = new FakeNode("destination");
    this.state = "suspended";
    this.made = [];
  }
  createMediaElementSource(el) { return this.track(new FakeNode("element", el)); }
  createMediaStreamSource(stream) { return this.track(new FakeNode("stream", stream)); }
  createGain() { return this.track(new FakeNode("gain")); }
  track(node) { this.made.push(node); return node; }
  async resume() { this.state = "running"; }
}

const gainFor = (ctx, from) => ctx.made.find((n) => n.kind === "element" && n.from === from).outputs[0];

test("levels default to music on, guide and monitor off", () => {
  assert.deepEqual(loadLevels(memoryStorage()), LEVELS);
  assert.deepEqual(LEVELS, { music: 1, guide: 0, monitor: 0 });
});

test("levels are remembered and kept in range; junk and broken storage fall back", () => {
  const s = memoryStorage();
  saveLevels({ music: 0.8, guide: 2, monitor: -1 }, s);
  assert.deepEqual(loadLevels(s), { music: 0.8, guide: 1, monitor: 0 });
  s.data.set("mixLevels", "nope");
  assert.deepEqual(loadLevels(s), LEVELS);
  assert.deepEqual(loadLevels({ getItem() { throw new Error("no"); } }), LEVELS);
});

test("an older guide volume is carried over", () => {
  assert.equal(loadLevels(memoryStorage({ guideVolume: "0.3" })).guide, 0.3);
});

test("music and guide each go through their own gain to the speakers", () => {
  const ctx = new FakeContext();
  const music = {};
  const guide = {};
  const mixer = createMixer(ctx, { music, guide }, { music: 0.9, guide: 0.25, monitor: 0 });
  assert.equal(gainFor(ctx, music).gain.value, 0.9);
  assert.equal(gainFor(ctx, guide).gain.value, 0.25);
  const bus = gainFor(ctx, music).outputs[0];
  assert.equal(gainFor(ctx, guide).outputs[0], bus, "one bus for the song");
  assert.equal(bus.outputs[0], ctx.destination);
  mixer.setLevel("guide", 0.6);
  assert.equal(gainFor(ctx, guide).gain.value, 0.6);
  mixer.setLevel("music", 7);
  assert.equal(gainFor(ctx, music).gain.value, 1, "kept in range");
  assert.deepEqual(mixer.levels(), { music: 1, guide: 0.6, monitor: 0 });
});

test("songs without a vocal track have no guide channel", () => {
  const ctx = new FakeContext();
  const mixer = createMixer(ctx, { music: {} });
  assert.equal(ctx.made.filter((n) => n.kind === "element").length, 1);
  mixer.setLevel("guide", 0.5); // harmless
});

test("the microphone monitor connects only while its level is above zero", () => {
  const ctx = new FakeContext();
  const mixer = createMixer(ctx, { music: {} });
  const stream = {};
  mixer.attachMic(stream);
  const source = () => ctx.made.find((n) => n.kind === "stream");
  assert.equal(source().outputs.length, 0, "silent monitor: nothing connected");
  mixer.setLevel("monitor", 0.5);
  const monitorGain = source().outputs[0];
  assert.equal(monitorGain.gain.value, 0.5);
  assert.equal(monitorGain.outputs[0], ctx.destination);
  mixer.setLevel("monitor", 0);
  assert.equal(source().outputs.length, 0, "disconnected at zero");
  mixer.setLevel("monitor", 0.4);
  mixer.detachMic();
  assert.equal(source().outputs.length, 0);
});

test("resume wakes a suspended context", async () => {
  const ctx = new FakeContext();
  await createMixer(ctx, { music: {} }).resume();
  assert.equal(ctx.state, "running");
});

test("without Web Audio the element volumes are used instead, and there is no monitor", () => {
  const music = { volume: 1 };
  const guide = { volume: 1 };
  const mixer = createElementMixer({ music, guide }, { music: 0.5, guide: 0.2, monitor: 0 });
  assert.equal(music.volume, 0.5);
  assert.equal(guide.volume, 0.2);
  mixer.setLevel("guide", 0.7);
  assert.equal(guide.volume, 0.7);
  assert.equal(mixer.canMonitor, false);
  mixer.attachMic({});
  mixer.setLevel("monitor", 1);
});

test("a pitch shifter goes between the song bus and the speakers, and comes out again", () => {
  const ctx = new FakeContext();
  const music = {};
  const mixer = createMixer(ctx, { music });
  const bus = gainFor(ctx, music).outputs[0];
  const shifter = new FakeNode("shifter");
  mixer.setShifter(shifter);
  assert.deepEqual(bus.outputs, [shifter]);
  assert.deepEqual(shifter.outputs, [ctx.destination]);
  mixer.setShifter(null);
  assert.deepEqual(bus.outputs, [ctx.destination]);
  assert.deepEqual(shifter.outputs, [], "the shifter is disconnected");
  assert.equal(mixer.context, ctx);
  assert.equal(createElementMixer({ music: { volume: 1 } }).canShift, false);
});

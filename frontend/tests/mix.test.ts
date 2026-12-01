import { test } from "node:test";
import assert from "node:assert/strict";
import { brokenStorage, memoryStorage, must } from "./helpers.ts";
import { LEVELS, createElementMixer, createMixer, loadLevels, mixModeOf, saveLevels, withMixMode } from "../js/mix.js";

/** A stand-in audio node that remembers what it was connected to. */
class FakeNode {
  kind: string;
  from: object | undefined;
  outputs: FakeNode[] = [];
  gain = { value: 1 };
  constructor(kind: string, from?: object) {
    this.kind = kind;
    this.from = from;
  }
  connect(node: FakeNode): FakeNode {
    this.outputs.push(node);
    return node;
  }
  disconnect(): void {
    this.outputs = [];
  }
  /** This fake, as the node the code under test asks for. */
  get node(): AudioNode {
    return this as unknown as AudioNode;
  }
}

class FakeContext {
  destination = new FakeNode("destination");
  state = "suspended";
  made: FakeNode[] = [];
  createMediaElementSource(el: object): FakeNode {
    return this.track(new FakeNode("element", el));
  }
  createMediaStreamSource(stream: object): FakeNode {
    return this.track(new FakeNode("stream", stream));
  }
  createMediaStreamDestination(): FakeNode & { stream: MediaStream } {
    const node = this.track(new FakeNode("tap")) as FakeNode & { stream: MediaStream };
    node.stream = { id: "the song" } as unknown as MediaStream;
    return node;
  }
  createGain(): FakeNode {
    return this.track(new FakeNode("gain"));
  }
  track(node: FakeNode): FakeNode {
    this.made.push(node);
    return node;
  }
  async resume(): Promise<void> {
    this.state = "running";
  }
  /** This fake, as the context the code under test asks for. */
  get audio(): AudioContext {
    return this as unknown as AudioContext;
  }
}

const element = (volume = 1): HTMLMediaElement => ({ volume }) as unknown as HTMLMediaElement;
const stream = {} as unknown as MediaStream;

const gainFor = (ctx: FakeContext, from: object): FakeNode => {
  const node = ctx.made.find((n) => n.kind === "element" && n.from === from)?.outputs[0];
  if (!node) throw new Error("no gain for that element");
  return node;
};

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
  assert.deepEqual(loadLevels(brokenStorage), LEVELS);
});

test("an older guide volume is carried over", () => {
  assert.equal(loadLevels(memoryStorage({ guideVolume: "0.3" })).guide, 0.3);
});

test("levels are remembered per song, and a new song starts from the last ones used", () => {
  const s = memoryStorage();
  saveLevels({ music: 0.2, guide: 1, monitor: 0 }, s, "a");
  saveLevels({ music: 1, guide: 0.4, monitor: 0 }, s, "b");
  assert.deepEqual(loadLevels(s, "a"), { music: 0.2, guide: 1, monitor: 0 });
  assert.deepEqual(loadLevels(s, "b"), { music: 1, guide: 0.4, monitor: 0 });
  assert.deepEqual(loadLevels(s, "c"), { music: 1, guide: 0.4, monitor: 0 }, "last saved, as the default");
  assert.deepEqual(loadLevels(s), { music: 1, guide: 0.4, monitor: 0 });
  assert.deepEqual(loadLevels(memoryStorage(), "c"), LEVELS);
});

test("the mix is the backing alone, the vocals alone, or both together as the original", () => {
  const start = { music: 0.3, guide: 0.6, monitor: 0.5 };
  assert.deepEqual(withMixMode(start, "backing"), { music: 1, guide: 0, monitor: 0.5 });
  assert.deepEqual(withMixMode(start, "vocals"), { music: 0, guide: 1, monitor: 0.5 });
  assert.deepEqual(withMixMode(start, "both"), { music: 1, guide: 1, monitor: 0.5 });
  assert.equal(mixModeOf({ music: 1, guide: 0, monitor: 0 }), "backing");
  assert.equal(mixModeOf({ music: 0, guide: 1, monitor: 0 }), "vocals");
  assert.equal(mixModeOf({ music: 1, guide: 1, monitor: 0 }), "both");
  assert.equal(mixModeOf({ music: 0.5, guide: 0.2, monitor: 0 }), "custom", "sliders set by hand fit none");
  assert.equal(mixModeOf({ music: 0, guide: 0, monitor: 0 }), "custom");
});

test("music and guide each go through their own gain to the speakers", () => {
  const ctx = new FakeContext();
  const music = element();
  const guide = element();
  const mixer = createMixer(ctx.audio, { music, guide }, { music: 0.9, guide: 0.25, monitor: 0 });
  assert.equal(gainFor(ctx, music).gain.value, 0.9);
  assert.equal(gainFor(ctx, guide).gain.value, 0.25);
  const bus = must(gainFor(ctx, music).outputs[0]);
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
  const mixer = createMixer(ctx.audio, { music: element() });
  assert.equal(ctx.made.filter((n) => n.kind === "element").length, 1);
  mixer.setLevel("guide", 0.5); // harmless
});

test("the microphone monitor connects only while its level is above zero", () => {
  const ctx = new FakeContext();
  const mixer = createMixer(ctx.audio, { music: element() });
  mixer.attachMic(stream);
  const source = (): FakeNode => must(ctx.made.find((n) => n.kind === "stream"));
  assert.equal(source().outputs.length, 0, "silent monitor: nothing connected");
  mixer.setLevel("monitor", 0.5);
  const monitorGain = must(source().outputs[0]);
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
  await createMixer(ctx.audio, { music: element() }).resume();
  assert.equal(ctx.state, "running");
});

test("without Web Audio the element volumes are used instead, and there is no monitor", () => {
  const music = element();
  const guide = element();
  const mixer = createElementMixer({ music, guide }, { music: 0.5, guide: 0.2, monitor: 0 });
  assert.equal(music.volume, 0.5);
  assert.equal(guide.volume, 0.2);
  mixer.setLevel("guide", 0.7);
  assert.equal(guide.volume, 0.7);
  assert.equal(mixer.canMonitor, false);
  mixer.attachMic(stream);
  mixer.setLevel("monitor", 1);
});

test("a pitch shifter goes between the song bus and the speakers, and comes out again", () => {
  const ctx = new FakeContext();
  const music = element();
  const mixer = createMixer(ctx.audio, { music });
  const bus = must(gainFor(ctx, music).outputs[0]);
  const shifter = new FakeNode("shifter");
  mixer.setShifter(shifter.node);
  assert.deepEqual(bus.outputs, [shifter]);
  assert.deepEqual(shifter.outputs, [ctx.destination]);
  mixer.setShifter(null);
  assert.deepEqual(bus.outputs, [ctx.destination]);
  assert.deepEqual(shifter.outputs, [], "the shifter is disconnected");
  assert.equal(mixer.context, ctx.audio);
  assert.equal(createElementMixer({ music: element() }).canShift, false);
});

test("another source (a stem) goes through its own gain onto the song's bus, so the key change reaches it too", () => {
  const ctx = new FakeContext();
  const music = element();
  const stem = element();
  const mixer = createMixer(ctx.audio, { music });
  const setStem = mixer.addSource(stem, 0.4);
  assert.equal(gainFor(ctx, stem).gain.value, 0.4);
  assert.equal(gainFor(ctx, stem).outputs[0], gainFor(ctx, music).outputs[0], "the same bus");
  setStem(1);
  assert.equal(gainFor(ctx, stem).gain.value, 1);
  setStem(-3);
  assert.equal(gainFor(ctx, stem).gain.value, 0, "kept in range");
});

test("without Web Audio another source is the element's own volume", () => {
  const stem = element(1);
  const mixer = createElementMixer({ music: element() });
  const setStem = mixer.addSource(stem, 0.3);
  assert.equal(stem.volume, 0.3);
  setStem(2);
  assert.equal(stem.volume, 1);
});

test("the song's sound can be tapped as a stream, and the tap follows the pitch shifter", () => {
  const ctx = new FakeContext();
  const music = element();
  const mixer = createMixer(ctx.audio, { music });
  const bus = must(gainFor(ctx, music).outputs[0]);
  assert.deepEqual(bus.outputs, [ctx.destination], "nothing taps the sound until asked");
  const song = mixer.tap?.();
  const tap = must(ctx.made.find((n) => n.kind === "tap"));
  assert.equal(song, (tap as unknown as { stream: MediaStream }).stream);
  assert.equal(mixer.tap?.(), song, "one tap, however often it is asked for");
  assert.deepEqual(bus.outputs, [ctx.destination, tap], "the speakers still get the song");
  const shifter = new FakeNode("shifter");
  mixer.setShifter(shifter.node);
  assert.deepEqual(bus.outputs, [shifter]);
  assert.deepEqual(shifter.outputs, [ctx.destination, tap], "the tapped sound is the shifted one, as heard");
  mixer.setShifter(null);
  assert.deepEqual(bus.outputs, [ctx.destination, tap]);
  assert.equal(createElementMixer({ music: element() }).tap, undefined, "without Web Audio there is nothing to tap");
});

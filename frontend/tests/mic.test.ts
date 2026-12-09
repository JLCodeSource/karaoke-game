import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, setGlobal } from "./fake-dom.ts";
import { fakeStream } from "./fake-rtc.ts";
import { MicUnsupportedError, playClicks, startMic, type MicFrame } from "../js/mic.js";

interface Posted {
  type: string;
  [field: string]: unknown;
}
class FakeNode {
  static last: FakeNode;
  static count = 0;
  port: { onmessage: ((m: { data: Posted }) => void) | null } = { onmessage: null };
  args: unknown[];
  constructor(...args: unknown[]) {
    this.args = args;
    FakeNode.last = this;
    FakeNode.count++;
  }
  say(data: Posted): void {
    this.port.onmessage?.({ data });
  }
}
class FakeContext {
  static last: FakeContext;
  static initial = "running";
  static withoutWorklet = false; // a page that is not a secure context has no audioWorklet at all
  state = FakeContext.initial;
  sampleRate = 48000;
  currentTime = 2;
  resumed = 0;
  closed = 0;
  modules: string[] = [];
  disconnected = 0;
  options: unknown;
  oscillators: { frequency: { value: number }; started: number | null; stopped: number | null }[] = [];
  audioWorklet: { addModule(url: URL): Promise<void> } | undefined = { addModule: async (url: URL) => void this.modules.push(String(url)) };
  constructor(options?: unknown) {
    this.options = options;
    if (FakeContext.withoutWorklet) this.audioWorklet = undefined;
    FakeContext.last = this;
  }
  async resume() {
    this.resumed++;
  }
  async close() {
    this.closed++;
  }
  createMediaStreamSource() {
    return { connect: () => {}, disconnect: () => void this.disconnected++ };
  }
  createOscillator() {
    const osc = {
      frequency: { value: 0 },
      started: null as number | null,
      stopped: null as number | null,
      connect: (x: unknown) => x,
      start(t: number) {
        osc.started = t;
      },
      stop(t: number) {
        osc.stopped = t;
      },
    };
    this.oscillators.push(osc);
    return osc;
  }
  createGain() {
    return { gain: { setValueAtTime() {}, exponentialRampToValueAtTime() {} }, connect: (x: unknown) => x };
  }
  destination = {};
}
const audios: { srcObject: unknown; muted: boolean; plays: number; reject: boolean }[] = [];
class FakeAudio {
  srcObject: unknown = null;
  muted = false;
  plays = 0;
  reject = true;
  constructor() {
    audios.push(this);
  }
  play() {
    this.plays++;
    return this.reject ? Promise.reject(new Error("autoplay")) : Promise.resolve();
  }
}
setGlobal("AudioContext", FakeContext);
setGlobal("AudioWorkletNode", FakeNode);
setGlobal("Audio", FakeAudio);
const clock = manualTimers();
const asked: unknown[] = [];
const mic = fakeStream(["audio"]);
setGlobal("navigator", { mediaDevices: { getUserMedia: async (c: unknown) => (asked.push(c), mic) } });

const noMicrophoneFrames = (_: MicFrame) => {};
/** Start a mic and answer the worklet's greeting. */
async function started(onFrame: (f: MicFrame) => void, options?: Parameters<typeof startMic>[1], greeting: Posted | null = { type: "ready", delaySeconds: 0.05 }) {
  const seen = FakeNode.count;
  const pending = startMic(onFrame, options);
  while (FakeNode.count === seen || FakeNode.last.port.onmessage === null) await new Promise((r) => setImmediate(r));
  if (greeting) FakeNode.last.say(greeting);
  return pending;
}

test("it asks for raw audio, loads the worklet next to it and reports its window delay and frames", async () => {
  FakeContext.initial = "suspended";
  const frames: MicFrame[] = [];
  const handle = await started((f) => frames.push(f), { deviceId: "dev1" });
  assert.deepEqual(asked[0], { audio: { deviceId: { exact: "dev1" }, echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
  assert.deepEqual(FakeContext.last.options, { latencyHint: "interactive" });
  assert.equal(FakeContext.last.resumed, 1);
  assert.match(FakeContext.last.modules[0] ?? "", /\/services\/pitch-worklet\.js$/);
  assert.deepEqual(FakeNode.last.args[2], { numberOfOutputs: 0 });
  assert.equal(handle.windowDelay, 0.05);
  assert.equal(handle.sampleRate, 48000);
  assert.equal(handle.stream, mic);
  assert.equal(audios.length, 0);

  FakeNode.last.say({ type: "pitch", hz: 440, clarity: 0.9, rms: 0.2, contextTime: 3 });
  FakeNode.last.say({ type: "pitch", hz: 880, clarity: 0.8, rms: 0.1, contextTime: 3.01 });
  FakeNode.last.say({ type: "pitch", hz: null, clarity: 0, rms: 0, contextTime: 3.02 });
  FakeNode.last.say({ type: "other" });
  assert.deepEqual(frames.map((f) => f.midi), [69, 81, null]);
  assert.deepEqual(frames[0], { midi: 69, hz: 440, clarity: 0.9, rms: 0.2, contextTime: 3 });

  await handle.stop();
  assert.equal(FakeNode.last.port.onmessage, null);
  assert.equal(FakeContext.last.disconnected, 1);
  assert.equal(mic.stopped, 1);
  assert.equal(FakeContext.last.closed, 1);
});

test("without a device id no device is demanded, and a running context is not resumed", async () => {
  FakeContext.initial = "running";
  asked.length = 0;
  await started(noMicrophoneFrames);
  assert.deepEqual(asked[0], { audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
  assert.equal(FakeContext.last.resumed, 0);
});

test("a stream from elsewhere (a phone) is used as it is, through a silent media element", async () => {
  asked.length = 0;
  const phone = fakeStream(["audio"]);
  const handle = await started(noMicrophoneFrames, { stream: phone });
  assert.equal(asked.length, 0);
  const keep = audios.at(-1);
  assert.equal(keep?.srcObject, phone);
  assert.equal(keep?.muted, true);
  assert.equal(keep?.plays, 1);
  assert.equal(handle.stream, phone);
  await handle.stop();
  assert.equal(keep?.srcObject, null);
  assert.equal(phone.stopped, 1);
});

test("if the worklet never greets, it carries on after two seconds with the default delay", async () => {
  await clock.run(); // let go of the greeting timers earlier tests left
  const pending = startMic(noMicrophoneFrames);
  while (!clock.pending.length) await new Promise((r) => setImmediate(r));
  assert.equal(clock.pending[0]?.ms, 2000);
  await clock.run();
  const handle = await pending;
  assert.equal(handle.windowDelay, 0.03);
});

test("playClicks schedules clicks on a fresh context and returns their start times", async () => {
  FakeContext.initial = "suspended";
  const before = performance.now() / 1000;
  const times = await playClicks({ count: 3, interval: 0.5, lead: 0.2 });
  const ctx = FakeContext.last;
  assert.equal(ctx.resumed, 1);
  assert.deepEqual(ctx.oscillators.map((o) => o.started), [2.2, 2.7, 3.2]);
  assert.deepEqual(ctx.oscillators.map((o) => o.stopped?.toFixed(1)), ["2.3", "2.8", "3.3"]);
  assert.equal(ctx.oscillators[0]?.frequency.value, 1000);
  assert.equal(times.length, 3);
  assert.ok(Math.abs((times[1] ?? 0) - (before + 0.2 + 0.5)) < 0.5);
  assert.equal(clock.pending.at(-1)?.ms, (0.2 + 1.5 + 0.5) * 1000);
  await clock.run();
  assert.equal(ctx.closed, 1);
  FakeContext.initial = "running";
  assert.equal((await playClicks()).length, 4); // defaults
});

test("a page with no audioWorklet (not a secure context) gets a typed error, not a TypeError, and lets the audio go", async () => {
  FakeContext.withoutWorklet = true;
  try {
    await assert.rejects(startMic(noMicrophoneFrames, { stream: mic }), (e: unknown) => {
      assert.ok(e instanceof MicUnsupportedError);
      assert.match(e.message, /HTTPS/);
      return true;
    });
    assert.equal(FakeContext.last.closed, 1);
  } finally {
    FakeContext.withoutWorklet = false;
  }
});

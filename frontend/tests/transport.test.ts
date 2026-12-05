import { test } from "node:test";
import assert from "node:assert/strict";
import { createTransport, heardDelay, outputDelay, type Transport, type TransportOptions } from "../js/transport.js";

/** A transport over a stand-in audio element, with animation frames run by hand. */
function handTransport(options: TransportOptions = {}) {
  const listeners: Record<string, () => void> = {};
  const audio = { currentTime: 0, addEventListener: (event: string, listener: () => void) => void (listeners[event] = listener) };
  const times: number[] = [];
  let queued: FrameRequestCallback | null = null;
  const transport: Transport = createTransport(audio as unknown as HTMLMediaElement, (x) => void times.push(x), {
    raf: (f) => ((queued = f), 1),
    caf: () => (queued = null),
    ...options,
  });
  return {
    audio,
    times,
    transport,
    fire: (event: string): void => listeners[event]?.(),
    /** Run the waiting animation frame, if any. */
    frame: (): void => (queued as FrameRequestCallback | null)?.(0),
    waiting: (): boolean => queued !== null,
  };
}

test("transport publishes audio time while playing and on seek", () => {
  const { audio, times, transport, fire, frame, waiting } = handTransport();
  fire("play");
  audio.currentTime = 1.5;
  frame();
  assert.equal(times.at(-1), 1.5);
  fire("pause");
  assert.equal(waiting(), false);
  transport.seek(3);
  assert.equal(audio.currentTime, 3);
  assert.equal(times.at(-1), 3);
});

test("with a gap between frames the transport publishes fewer, larger steps, yet a pause or seek shows at once", () => {
  let ms = 0;
  let gap = 125;
  const { audio, times, transport, fire, frame } = handTransport({ now: () => ms, gapMs: () => gap });
  fire("play");
  const frameAt = (at: number): void => {
    ms = at;
    audio.currentTime = at / 1000;
    frame();
  };
  for (let at = 0; at <= 300; at += 50) frameAt(at); // 50 ms apart: 0, 50, 100, ... 300
  assert.deepEqual(times, [0, 0.15, 0.3], "one step every 125 ms or more, not every frame");
  transport.seek(5);
  assert.equal(times.at(-1), 5, "a seek is shown straight away");
  frameAt(320);
  assert.equal(times.at(-1), 5, "the next step still waits its turn");
  gap = 0;
  frameAt(330);
  frameAt(340);
  assert.deepEqual(times.slice(-2), [0.33, 0.34], "without a gap, every frame");
  fire("pause");
  assert.equal(times.at(-1), 0.34);
});

test("outputDelay: a Bluetooth-like 0.4 s output puts the display 0.4 s behind the element clock", () => {
  const elementTime = 10;
  assert.equal(elementTime - outputDelay({ outputLatency: 0.4, baseLatency: 0.01 }), 9.6);
});
test("outputDelay: falls back to baseLatency, then to nothing", () => {
  assert.equal(outputDelay({ outputLatency: 0, baseLatency: 0.02 }), 0.02);
  assert.equal(outputDelay({}), 0);
  assert.equal(outputDelay(null), 0);
  assert.equal(outputDelay({ outputLatency: NaN }), 0);
  assert.equal(outputDelay({ outputLatency: 30 }), 1);
});

test("heardDelay adds the key shifter, the browser's output latency and the singer's own setting", () => {
  assert.equal(heardDelay(0.125, { outputLatency: 0.25 }, 0.5), 0.875);
  assert.equal(heardDelay(0, null, 0), 0);
});

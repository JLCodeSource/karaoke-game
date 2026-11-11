import { test } from "node:test";
import assert from "node:assert/strict";
import { createTransport } from "../js/transport.js";

test("transport publishes audio time while playing and on seek", () => {
  const listeners = {};
  const audio = { currentTime: 0, addEventListener: (e, f) => (listeners[e] = f) };
  const times = [];
  let queued = null;
  const t = createTransport(audio, (x) => times.push(x), { raf: (f) => ((queued = f), 1), caf: () => (queued = null) });
  listeners.play();
  audio.currentTime = 1.5;
  queued();
  assert.equal(times.at(-1), 1.5);
  listeners.pause();
  assert.equal(queued, null);
  t.seek(3);
  assert.equal(audio.currentTime, 3);
  assert.equal(times.at(-1), 3);
});

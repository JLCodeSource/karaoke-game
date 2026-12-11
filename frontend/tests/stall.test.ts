import { test } from "node:test";
import assert from "node:assert/strict";
import { createStallWatch, mediaCounters, RETRY_CAP_MS, STALL_MS, type StallEvent } from "../js/stall.js";

function watching() {
  let now = 0;
  const watch = createStallWatch(() => now);
  const at = (ms: number, counters: Record<string, number>): StallEvent => {
    now = ms;
    return watch.sample(counters);
  };
  return { watch, at };
}

test("counters that keep moving are never a stall", () => {
  const { watch, at } = watching();
  for (let i = 1; i <= 20; i++) assert.equal(at(i * 1000, { audio: i, video: i }), null);
  assert.equal(watch.stalled, false);
});

test("one counter standing still for STALL_MS is a stall, said once, and its moving again is the recovery", () => {
  const { watch, at } = watching();
  at(0, { audio: 1, video: 1 });
  assert.equal(at(STALL_MS - 1, { audio: 2, video: 1 }), null);
  assert.equal(at(STALL_MS, { audio: 3, video: 1 }), "stall");
  assert.equal(watch.stalled, true);
  assert.equal(at(STALL_MS + 1000, { audio: 4, video: 1 }), null);
  assert.equal(at(STALL_MS + 2000, { audio: 5, video: 2 }), "recovered");
  assert.equal(watch.stalled, false);
});

test("media that never starts is a stall too", () => {
  const { at } = watching();
  at(0, { audio: 0 });
  assert.equal(at(STALL_MS, { audio: 0 }), "stall");
});

test("a stall that lasts asks to try again, waiting longer each time up to a cap", () => {
  const { at } = watching();
  at(0, { audio: 1 });
  const tries: number[] = [];
  for (let ms = 1000; ms <= 120_000; ms += 1000) {
    const event = at(ms, { audio: 1 });
    if (event === "stall" || event === "retry") tries.push(ms);
  }
  const gaps = tries.slice(1).map((t, i) => t - tries[i]!);
  assert.deepEqual(gaps.slice(0, 3), [STALL_MS, STALL_MS * 2, STALL_MS * 4]);
  assert.equal(Math.max(...gaps), RETRY_CAP_MS);
});

test("a replaced call starts counting again, and stays stalled until its media moves", () => {
  const { watch, at } = watching();
  at(0, { audio: 500 });
  assert.equal(at(STALL_MS, { audio: 500 }), "stall");
  watch.restart();
  assert.equal(at(STALL_MS + 1000, { audio: 0 }), null);
  assert.equal(watch.stalled, true);
  assert.equal(at(STALL_MS + 2000, { audio: 7 }), "recovered");
});

test("a kind no longer expected is forgotten: a camera switched off is no stall", () => {
  const { at } = watching();
  at(0, { audio: 1, video: 1 });
  for (let i = 1; i <= 10; i++) assert.equal(at(i * 1000, { audio: 1 + i }), null);
});

test("with nothing to watch, nothing changes", () => {
  const { watch, at } = watching();
  at(0, { audio: 1 });
  assert.equal(at(STALL_MS, { audio: 1 }), "stall");
  assert.equal(at(STALL_MS + 1000, {}), null);
  assert.equal(watch.stalled, true);
});

test("the counters read from getStats: frames for received video, packets otherwise, 0 where there is no report", () => {
  const reports = [
    { type: "inbound-rtp", kind: "audio", packetsReceived: 40 },
    { type: "inbound-rtp", kind: "video", packetsReceived: 90, framesDecoded: 12 },
    { type: "outbound-rtp", kind: "audio", packetsSent: 33 },
    { type: "candidate-pair" },
  ];
  assert.deepEqual(mediaCounters(reports, "inbound", ["audio", "video"]), { audio: 40, video: 12 });
  assert.deepEqual(mediaCounters(reports, "outbound", ["audio", "video"]), { audio: 33, video: 0 });
  assert.deepEqual(mediaCounters(reports, "inbound", []), {});
});

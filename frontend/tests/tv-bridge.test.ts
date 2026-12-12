import { test } from "node:test";
import assert from "node:assert/strict";
import { REPORT_SOURCE, VIDEO_SINK, installVideoSink, tvVideoPublisher, createReporter, parseReport, tvPlayerSearch } from "../js/tv-bridge.js";

function target(): { posted: { message: unknown; origin: string }[]; postMessage(message: unknown, origin: string): void } {
  const posted: { message: unknown; origin: string }[] = [];
  return { posted, postMessage: (message, origin) => void posted.push({ message, origin }) };
}

test("the player reports its score to the page that frames it, only to its own origin", () => {
  const t = target();
  const report = createReporter(t, "https://game.test");
  report.score(42);
  report.ended(77);
  assert.deepEqual(t.posted, [
    { message: { source: REPORT_SOURCE, type: "score", score: 42 }, origin: "https://game.test" },
    { message: { source: REPORT_SOURCE, type: "ended", score: 77 }, origin: "https://game.test" },
  ]);
});

test("a score that has not changed is not sent again", () => {
  const t = target();
  const report = createReporter(t, "https://game.test");
  report.score(10);
  report.score(10);
  report.score(11);
  assert.deepEqual(
    t.posted.map((p) => (p.message as { score: number }).score),
    [10, 11],
  );
});

test("a player that is not on a TV reports to nobody", () => {
  const report = createReporter(null, "https://game.test");
  assert.doesNotThrow(() => {
    report.score(1);
    report.ended(1);
  });
});

test("reports are told from other messages", () => {
  assert.deepEqual(parseReport({ source: REPORT_SOURCE, type: "score", score: 5 }), { source: REPORT_SOURCE, type: "score", score: 5 });
  assert.deepEqual(parseReport({ source: REPORT_SOURCE, type: "ended", score: 0 }), { source: REPORT_SOURCE, type: "ended", score: 0 });
  assert.equal(parseReport({ source: "other", type: "score", score: 5 }), null);
  assert.equal(parseReport({ source: REPORT_SOURCE, type: "dance", score: 5 }), null);
  assert.equal(parseReport({ source: REPORT_SOURCE, type: "score", score: "5" }), null);
  assert.equal(parseReport({ source: REPORT_SOURCE, type: "score", score: Number.NaN }), null);
  assert.equal(parseReport("score"), null);
  assert.equal(parseReport(null), null);
});

test("the TV opens the player on a turn, in TV mode", () => {
  assert.equal(tvPlayerSearch({ song_id: "s1", singers: ["Ann", "Bob"] }), "?id=s1&singer=Ann+%26+Bob&queue=1&tv=1");
  assert.equal(tvPlayerSearch({ song_id: "s1", singers: [] }), "?id=s1&queue=1&tv=1");
  assert.equal(tvPlayerSearch({ song_id: "s1", singers: [] }, { debug: "pitch", fakemic: true }), "?id=s1&queue=1&debug=pitch&tv=1&fakemic=1");
});

test("the player publishes video to the page that frames it, and only in TV mode", () => {
  const shown: unknown[] = [];
  const parent = { [VIDEO_SINK]: { show: (stream: unknown) => void shown.push(stream) } };
  assert.equal(tvVideoPublisher("?song=1", parent), undefined, "not on a TV");
  assert.equal(tvVideoPublisher("?tv=1", null), undefined, "not in a frame");
  const publish = tvVideoPublisher("?tv=1&fakemic=1", parent);
  publish?.("stream" as unknown as MediaStream);
  publish?.(null);
  assert.deepEqual(shown, ["stream", null]);
});

test("a TV page that cannot take video, or whose frame is on another origin, does not break the player", () => {
  const none = tvVideoPublisher("?tv=1", {});
  assert.doesNotThrow(() => none?.(null));
  const hostile = tvVideoPublisher("?tv=1", { get [VIDEO_SINK](): never { throw new Error("cross-origin"); } });
  assert.doesNotThrow(() => hostile?.(null));
});

test("the TV page offers its sink to the player in the frame", () => {
  const win: Record<string, unknown> = {};
  const sink = { show() {} };
  installVideoSink(win, sink);
  assert.equal(win[VIDEO_SINK], sink);
});

test("the TV page can ask the player for the song's sound, and gets nothing when it cannot be had", async () => {
  const { BACKING_HOOK, backingOf, installBackingHook } = await import("../js/tv-bridge.js");
  const song = { id: "the song" } as unknown as MediaStream;
  const player = {};
  assert.equal(backingOf(player), null, "a player that offers nothing");
  assert.equal(backingOf(null), null, "no player in the frame");
  let mixer: { tap?(): MediaStream | null } | null = null;
  installBackingHook(player, () => mixer);
  assert.equal(typeof (player as Record<string, unknown>)[BACKING_HOOK], "function");
  assert.equal(backingOf(player), null, "the mixer is made at the first Play");
  mixer = { tap: () => song };
  assert.equal(backingOf(player), song);
  mixer = {};
  assert.equal(backingOf(player), null, "a mixer without Web Audio has no tap");
  (player as Record<string, unknown>)[BACKING_HOOK] = () => {
    throw new Error("broken");
  };
  assert.equal(backingOf(player), null, "a player that fails never reaches the recording");
});

test("a TV player asks the TV page to record, and any failure there means nothing is recorded", async () => {
  const { tvRecordingRequester, VIDEO_SINK } = await import("../js/tv-bridge.js");
  const asked: unknown[] = [];
  const page = { [VIDEO_SINK]: { show() {}, record: async (r: unknown) => (asked.push(r), "on" as const) } };
  assert.equal(tvRecordingRequester("?id=s1", page), undefined, "not a TV player: there is no one to ask");
  assert.equal(tvRecordingRequester("?tv=1", null), undefined, "not in a frame");
  const request = tvRecordingRequester("?id=s1&tv=1", page);
  assert.equal(await request?.({ on: true, overlay: true }), "on");
  assert.deepEqual(asked, [{ on: true, overlay: true }]);
  assert.equal(await tvRecordingRequester("?tv=1", { [VIDEO_SINK]: { show() {} } })?.({ on: true, overlay: false }), "off", "a page that cannot record");
  assert.equal(await tvRecordingRequester("?tv=1", {})?.({ on: true, overlay: false }), "off", "a page without a sink");
  const broken = { [VIDEO_SINK]: { show() {}, record: async () => Promise.reject(new Error("no")) } };
  assert.equal(await tvRecordingRequester("?tv=1", broken)?.({ on: true, overlay: false }), "off");
});

test("the TV page tells the player where recording stands, for the phone", async () => {
  const { RECORDING_STATE_HOOK, installRecordingStateHook, pushRecordingState } = await import("../js/tv-bridge.js");
  const heard: string[] = [];
  const player = {};
  pushRecordingState(player, "on"); // nothing installed yet: nothing happens
  pushRecordingState(null, "on");
  installRecordingStateHook(player, (state) => void heard.push(state));
  assert.equal(typeof (player as Record<string, unknown>)[RECORDING_STATE_HOOK], "function");
  pushRecordingState(player, "on");
  pushRecordingState(player, "off");
  assert.deepEqual(heard, ["on", "off"]);
  (player as Record<string, unknown>)[RECORDING_STATE_HOOK] = () => {
    throw new Error("gone");
  };
  pushRecordingState(player, "on"); // a player that fails never breaks the TV page
});

test("when the song ends, the player tells the TV what to keep of the result, if anything", () => {
  const t = target();
  const report = createReporter(t, "https://game.test");
  report.ended(77, { judgements: { perfect: 3 } });
  report.ended(0, null); // nothing sung: nothing to keep
  assert.deepEqual(
    t.posted.map((p) => p.message),
    [
      { source: REPORT_SOURCE, type: "ended", score: 77, details: { judgements: { perfect: 3 } } },
      { source: REPORT_SOURCE, type: "ended", score: 0 },
    ],
  );
  const ended = { source: REPORT_SOURCE, type: "ended", score: 77 };
  assert.deepEqual(parseReport({ ...ended, details: { combo: { best: 4 } } }), { ...ended, details: { combo: { best: 4 } } });
  for (const details of [null, "lots", 5, [1, 2]]) assert.deepEqual(parseReport({ ...ended, details }), ended, "only an object is details");
});

test("a second singer's own result travels with the end of the song, and a garbled one is left out", () => {
  const sent: object[] = [];
  const report = createReporter({ postMessage: (message: object) => void sent.push(message) }, "https://game.test");
  const second = { name: "Bo", score: 35, details: { combo: { best: 2 } } };
  report.ended(77, { combo: { best: 9 } }, second);
  assert.deepEqual(parseReport(sent[0])?.second, second);
  for (const garbled of [{ name: "", score: 1, details: {} }, { name: "Bo", score: "1", details: {} }, { name: "Bo", score: 1 }, "Bo"]) {
    assert.equal(parseReport({ source: REPORT_SOURCE, type: "ended", score: 1, second: garbled })?.second, undefined);
  }
});

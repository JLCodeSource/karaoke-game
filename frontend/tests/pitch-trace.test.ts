import { test } from "node:test";
import assert from "node:assert/strict";
import { fetchStub, must, reply } from "./helpers.ts";
import { createSmoother } from "../js/pitch.js";
import { FIELDS, TRACE_URL, createTraceBuffer, createTraceSession, framesOf, replayTrace, toTraceFrame, traceDownload, traceRequested, type TraceFrame } from "../js/pitch-trace.js";

/** One invented frame: a sung A3 at 220 Hz, unless told otherwise. */
function frame(i: number, over: Partial<TraceFrame> = {}): TraceFrame {
  return { t: i * 10, source: "phone", detector: "mpm", hz: 220, clarity: 0.9, rms: 0.05, voiced: true, smoothedHz: 220, shownMidi: 57, targetMidi: 57, songTime: i / 100, ...over };
}

test("only ?debug=pitch asks for a trace", () => {
  assert.equal(traceRequested("?debug=pitch"), true);
  assert.equal(traceRequested("?song=1&debug=pitch"), true);
  assert.equal(traceRequested("?debug"), false);
  assert.equal(traceRequested("?debug=other"), false);
  assert.equal(traceRequested(""), false);
});

test("the buffer keeps the newest frames, one row per frame in the server's column order", () => {
  const buffer = createTraceBuffer({ capacity: 3, now: () => Date.UTC(2026, 10, 25, 10) });
  for (let i = 0; i < 5; i++) buffer.record(frame(i));
  assert.equal(buffer.size, 3);
  const trace = buffer.snapshot();
  assert.deepEqual(trace.fields, FIELDS);
  assert.equal(trace.fields.length, 11);
  assert.equal(trace.started_at, "2026-11-25T10:00:00.000Z");
  assert.deepEqual(trace.rows.map((r) => r[0]), [20, 30, 40]);
  assert.deepEqual(must(trace.rows[0]), [20, "phone", "mpm", 220, 0.9, 0.05, true, 220, 57, 57, 0.02]);
  assert.deepEqual(framesOf(trace)[0], frame(2));
  buffer.clear();
  assert.equal(buffer.size, 0);
});

test("with the switch off nothing is recorded and nothing is uploaded", async () => {
  const calls: string[] = [];
  const session = createTraceSession({ enabled: false, fetchImpl: fetchStub((url) => (calls.push(url), reply())) });
  for (let i = 0; i < 10; i++) session.record(frame(i));
  assert.equal(await session.finish(), null);
  assert.deepEqual(calls, []);
});

test("with it on, finishing uploads the run's trace once and starts afresh", async () => {
  const sent: { url: string; init: RequestInit | undefined }[] = [];
  const fetchImpl = fetchStub((url, init) => (sent.push({ url, init }), reply({ trace_id: "abc123", frames: 4 }, { status: 201 })));
  const session = createTraceSession({ enabled: true, fetchImpl });
  for (let i = 0; i < 4; i++) session.record(frame(i, { source: i < 2 ? "laptop" : "phone" }));
  const outcome = must(await session.finish());
  assert.deepEqual([outcome.uploaded, outcome.traceId, outcome.trace.rows.length], [true, "abc123", 4]);
  assert.equal(sent.length, 1);
  assert.equal(must(sent[0]).url, TRACE_URL);
  assert.equal(must(sent[0]).init?.method, "POST");
  assert.deepEqual(must(sent[0]).init?.headers, { "Content-Type": "application/json" });
  assert.deepEqual(JSON.parse(String(must(sent[0]).init?.body)), outcome.trace);
  assert.equal(await session.finish(), null, "nothing new since the upload");
  assert.equal(sent.length, 1);
});

test("a refused or failed upload still hands back the trace for download", async () => {
  const refused = createTraceSession({ enabled: true, fetchImpl: fetchStub(() => reply({}, { status: 413 })) });
  refused.record(frame(0));
  const a = must(await refused.finish());
  assert.deepEqual([a.uploaded, a.error, a.trace.rows.length], [false, "upload refused (413)", 1]);
  const offline = createTraceSession({ enabled: true, fetchImpl: () => Promise.reject(new Error("offline")) });
  offline.record(frame(0));
  const b = must(await offline.finish());
  assert.deepEqual([b.uploaded, b.error, b.trace.rows.length], [false, "offline", 1]);
});

/** Steady A3 with an octave-down glitch every 9th frame and a two-frame dropout every 20th. */
function glitchyTrace(): ReturnType<ReturnType<typeof createTraceBuffer>["snapshot"]> {
  const buffer = createTraceBuffer({ now: () => 0 });
  for (let i = 0; i < 60; i++) {
    const dropout = i % 20 === 10 || i % 20 === 11;
    const octave = !dropout && i % 9 === 4;
    const hz = dropout ? null : octave ? 110 : 220;
    buffer.record(frame(i, { hz, voiced: hz !== null, clarity: hz === null ? 0.2 : 0.9, smoothedHz: hz, shownMidi: hz === null ? null : 57 }));
  }
  return buffer.snapshot();
}

test("replaying a trace through the detector's own output counts its jumps and dropouts", () => {
  const replay = replayTrace(glitchyTrace());
  assert.equal(replay.points.length, 60);
  assert.equal(replay.dropouts, 3, "voiced, silent, voiced again");
  assert.equal(replay.jumps, 12, "each of the six glitches jumps away and back");
  assert.equal(must(replay.points[4]).hz, 110);
  assert.equal(must(replay.points[4]).midi, 45);
});

test("a candidate smoother can be tried on the same trace", () => {
  const raw = replayTrace(glitchyTrace());
  const smoothed = replayTrace(glitchyTrace(), createSmoother(5));
  assert.ok(smoothed.jumps < raw.jumps, `median of 5 removes single-frame jumps (${smoothed.jumps} < ${raw.jumps})`);
  assert.equal(smoothed.jumps, 0);
  assert.equal(smoothed.points.length, raw.points.length);
  assert.equal(must(smoothed.points[4]).shownHz, 220);
});

test("the download is a named file of the trace's JSON", async () => {
  const made: Blob[] = [];
  const trace = createTraceBuffer({ now: () => Date.UTC(2026, 10, 25, 10, 30, 5) }).snapshot();
  const { url, filename } = traceDownload(trace, (blob) => (made.push(blob), "blob:synthetic"));
  assert.deepEqual([url, filename], ["blob:synthetic", "pitch-trace-2026-11-25T10-30-05.json"]);
  assert.deepEqual(JSON.parse(await must(made[0]).text()), trace);
});

test("a detector frame and what the player did with it make one trace frame", () => {
  const context = { t: 120, source: "laptop" as const, songTime: 3.5, shownMidi: 57.2, targetMidi: 57 };
  const voiced = toTraceFrame({ midi: 57.2, hz: 221, clarity: 0.93, rms: 0.04 }, context);
  assert.equal(voiced.voiced, true);
  assert.deepEqual([voiced.hz, voiced.clarity, voiced.rms, voiced.detector, voiced.source], [221, 0.93, 0.04, "mpm", "laptop"]);
  assert.ok(Math.abs(must(voiced.smoothedHz) - 440 * 2 ** ((57.2 - 69) / 12)) < 1e-9, "the frequency the scorer was given");
  assert.deepEqual([voiced.t, voiced.songTime, voiced.shownMidi, voiced.targetMidi], [120, 3.5, 57.2, 57]);
  const silent = toTraceFrame({ midi: null, hz: null, clarity: 0.1, rms: 0.001 }, { ...context, shownMidi: null, targetMidi: null });
  assert.deepEqual([silent.voiced, silent.hz, silent.smoothedHz, silent.shownMidi, silent.targetMidi], [false, null, null, null, null]);
  const pretend = toTraceFrame({ midi: 60 }, { ...context, source: "fake" });
  assert.deepEqual([pretend.hz, pretend.clarity, pretend.rms, pretend.detector, pretend.voiced], [null, 0, 0, "fake", true]);
});

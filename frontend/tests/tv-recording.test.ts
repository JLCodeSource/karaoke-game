import { test } from "node:test";
import assert from "node:assert/strict";
import { fakeStream, fakeTrack, streamOf } from "./fake-rtc.ts";
import { createPerformanceRecorder, FRAME_HEIGHT, FRAME_RATE, FRAME_WIDTH, VIDEO_BITS_PER_SECOND, type ComposeAudio, type ComposerEnv, type PerformanceParts } from "../js/tv-recording.js";

type Draw = { image: unknown; w: number; h: number; y: number };

/** A recorder, canvas, audio graph and clock that only keep notes of what was asked of them. */
function bench() {
  const draws: Draw[] = [];
  const connected: { from: MediaStream; to: unknown }[] = [];
  const log: string[] = [];
  const canvasTrack = fakeTrack("video");
  const mixTrack = fakeTrack("audio");
  const timers: { fn: () => void; ms: number; live: boolean }[] = [];
  const recorders: FakeRecorder[] = [];
  class FakeRecorder {
    static isTypeSupported = (t: string): boolean => t === "video/webm;codecs=vp8,opus";
    options: { mimeType?: string; videoBitsPerSecond?: number } | undefined;
    stream: MediaStream;
    mimeType = "video/webm;codecs=vp8,opus";
    ondataavailable: (event: { data: Blob }) => void = () => {};
    onstop: () => void = () => {};
    constructor(stream: MediaStream, options?: { mimeType?: string; videoBitsPerSecond?: number }) {
      this.stream = stream;
      this.options = options;
      recorders.push(this);
    }
    start(): void {
      log.push("recorder started");
      this.ondataavailable({ data: new Blob(["vid"]) });
    }
    stop(): void {
      log.push("recorder stopped");
      this.onstop();
    }
  }
  const mix = { stream: streamOf([mixTrack]) };
  const audio: ComposeAudio = {
    createMediaStreamSource: (from) => ({ connect: (to) => void connected.push({ from, to }) }),
    createMediaStreamDestination: () => mix,
    close: async () => void log.push("audio closed"),
  };
  const canvas = {
    width: 0,
    height: 0,
    getContext: () => ({ fillStyle: "", fillRect() {}, drawImage: (image: unknown, _x: number, y: number, w: number, h: number) => void draws.push({ image, w, h, y }) }),
    captureStream: (fps: number) => (log.push(`capture ${fps}`), streamOf([canvasTrack])),
  };
  const picture = { videoWidth: 640, videoHeight: 360, play: async () => void log.push("camera playing"), pause: () => void log.push("camera paused") };
  const env: ComposerEnv = {
    RecorderImpl: FakeRecorder as unknown as typeof MediaRecorder,
    makeCanvas: () => canvas,
    makeVideo: () => picture,
    makeAudio: () => audio,
    makeStream: streamOf,
    setTimer: (fn, ms) => {
      const timer = { fn, ms, live: true };
      timers.push(timer);
      return timer;
    },
    clearTimer: (handle) => void ((handle as { live: boolean }).live = false),
  };
  const frame = (): void => timers.filter((t) => t.live).forEach((t) => t.fn());
  return { env, draws, connected, log, canvas, canvasTrack, mixTrack, mix, timers, recorders, picture, frame };
}

const singer = (): MediaStream => fakeStream(["video", "audio"]);

test("the picture is a canvas of the camera, and the voice and the backing are mixed into one sound", async () => {
  const b = bench();
  const voice = singer();
  const backing = fakeStream(["audio"]);
  const rec = createPerformanceRecorder({ singer: voice, backing, overlay: null }, b.env);
  await rec.start();
  assert.deepEqual([b.canvas.width, b.canvas.height], [FRAME_WIDTH, FRAME_HEIGHT]);
  assert.ok(b.log.includes(`capture ${FRAME_RATE}`));
  const recorder = b.recorders[0];
  assert.deepEqual(recorder?.stream.getTracks(), [b.canvasTrack, b.mixTrack], "one picture track, one sound track");
  assert.equal(recorder?.options?.mimeType, "video/webm;codecs=vp8,opus");
  assert.equal(recorder?.options?.videoBitsPerSecond, VIDEO_BITS_PER_SECOND);
  assert.deepEqual(b.connected.map((c) => c.from), [voice, backing]);
  assert.ok(b.connected.every((c) => c.to === b.mix), "both go to the one mix that is recorded");
});

test("without a backing stream the video still has the singer's voice", async () => {
  const b = bench();
  const voice = singer();
  await createPerformanceRecorder({ singer: voice, backing: null, overlay: null }, b.env).start();
  assert.deepEqual(b.connected.map((c) => c.from), [voice]);
});

test("each frame draws the camera, then the lyrics and score over it when asked", async () => {
  const b = bench();
  const overlay = { id: "player canvas" };
  const parts: PerformanceParts = { singer: singer(), backing: null, overlay: () => overlay as unknown as CanvasImageSource };
  await createPerformanceRecorder(parts, b.env).start();
  b.frame();
  assert.equal(b.draws.length, 2);
  assert.equal(b.draws[0]?.image, b.picture);
  assert.equal(b.draws[1]?.image, overlay);
  assert.ok((b.draws[1]?.y ?? 0) > FRAME_HEIGHT / 2, "the words sit in the lower half, clear of the face");
  assert.equal(b.timers[0]?.ms, Math.round(1000 / FRAME_RATE));
});

test("a plain recording draws the camera only, and an overlay that is not ready is skipped", async () => {
  const plain = bench();
  await createPerformanceRecorder({ singer: singer(), backing: null, overlay: null }, plain.env).start();
  plain.frame();
  assert.equal(plain.draws.length, 1);
  const waiting = bench();
  await createPerformanceRecorder({ singer: singer(), backing: null, overlay: () => null }, waiting.env).start();
  waiting.frame();
  assert.equal(waiting.draws.length, 1);
});

test("stopping hands back the video and lets everything go", async () => {
  const b = bench();
  const rec = createPerformanceRecorder({ singer: singer(), backing: null, overlay: null }, b.env);
  await rec.start();
  const { blob, offsetMs } = await rec.stop();
  assert.equal(await blob.text(), "vid");
  assert.equal(blob.type, "video/webm;codecs=vp8,opus");
  assert.equal(offsetMs, 0, "the video holds the backing itself: nothing to line up");
  assert.ok(b.timers.every((t) => !t.live), "no more frames are drawn");
  assert.equal(b.canvasTrack.stops, 1);
  assert.ok(b.log.includes("audio closed"));
  assert.ok(b.log.includes("camera paused"));
});

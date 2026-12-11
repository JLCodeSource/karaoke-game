import { test } from "node:test";
import assert from "node:assert/strict";
import { fakeStream, fakeTrack, streamOf } from "./fake-rtc.ts";

import { createPerformanceKeeper, createPerformanceRecorder, FRAME_HEIGHT, FRAME_RATE, FRAME_WIDTH, VIDEO_BITS_PER_SECOND, type ComposeAudio, type ComposerEnv, type ConsentState, type KeptTurn, type PerformanceKeeperOptions, type PerformanceParts, type PerformanceRecorder as Recorder } from "../js/tv-recording.js";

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

// the keeper: who agreed, and when the video is made and kept ---------------------------------------------------

/** A queued turn as the TV gets it; with has_account, a signed-in singer queued it for themself. */
const turnOf = (songId: string, hasAccount = true): KeptTurn => ({ entry_id: `turn-${songId}`, song_id: songId, has_account: hasAccount });

function keeperBench(hostOnTv = true) {
  const states: ConsentState[] = [];
  const composed: { parts: PerformanceParts; started: number; stopped: number; discarded: number }[] = [];
  const uploads: { entryId: string; blob: Blob }[] = [];
  const backing = fakeStream(["audio"]);
  const overlayImage = { id: "roll" } as unknown as CanvasImageSource;
  let uploadFails = false;
  const options: PerformanceKeeperOptions = {
    hostOnTv: async () => hostOnTv,
    backing: () => backing,
    overlay: () => overlayImage,
    onState: (state) => void states.push(state),
    compose: (parts): Recorder => {
      const made = { parts, started: 0, stopped: 0, discarded: 0 };
      composed.push(made);
      return {
        start: async () => void made.started++,
        stop: async () => (made.stopped++, { blob: new Blob(["v"], { type: "video/webm" }), offsetMs: 0 }),
      };
    },
    upload: async (entryId, blob) => {
      if (uploadFails) throw new Error("down");
      uploads.push({ entryId, blob });
    },
  };
  const keeper = createPerformanceKeeper(options);
  return { keeper, states, composed, uploads, backing, overlayImage, failUploads: () => (uploadFails = true) };
}

test("a performance is not recorded unless the singer agreed", async () => {
  const b = keeperBench();
  b.keeper.turn(turnOf("s1"));
  b.keeper.singer(fakeStream(["video", "audio"]));
  assert.equal(b.keeper.state(), "off");
  await b.keeper.playing();
  assert.equal(b.composed.length, 0);
  assert.equal(await b.keeper.ended(), false);
  assert.deepEqual(b.uploads, []);
});

test("asking to record needs a turn with an account: a guest's turn keeps no video, whoever is signed in on the TV", async () => {
  const b = keeperBench();
  b.keeper.turn(turnOf("s1", false));
  b.keeper.singer(fakeStream(["video", "audio"]));
  assert.equal(await b.keeper.request({ on: true, overlay: false }), "needs-account");
  await b.keeper.playing();
  assert.equal(b.composed.length, 0);
  assert.deepEqual(b.states, ["needs-account"]);
});

test("with no host signed in on the TV nothing is recorded, even on a turn with an account, and the phone is told why", async () => {
  const b = keeperBench(false);
  b.keeper.turn(turnOf("s1"));
  b.keeper.singer(fakeStream(["video", "audio"]));
  assert.equal(await b.keeper.request({ on: true, overlay: false }), "needs-host");
  await b.keeper.playing();
  assert.equal(b.composed.length, 0);
  assert.deepEqual(b.states, ["needs-host"]);
  assert.equal(await b.keeper.ended(), false);
});

test("the singer agrees, the song starts, the video is made, and it is saved for the turn at the end", async () => {
  const b = keeperBench();
  const camera = fakeStream(["video", "audio"]);
  b.keeper.turn(turnOf("s1"));
  b.keeper.singer(camera);
  assert.equal(await b.keeper.request({ on: true, overlay: false }), "on");
  await b.keeper.playing();
  await b.keeper.playing(); // every score report says "playing": it begins once
  assert.equal(b.composed.length, 1);
  assert.equal(b.composed[0]?.started, 1);
  assert.equal(b.composed[0]?.parts.singer, camera);
  assert.equal(b.composed[0]?.parts.backing, b.backing);
  assert.equal(b.composed[0]?.parts.overlay, null, "no lyrics and score unless asked");
  assert.equal(await b.keeper.ended(), true);
  assert.equal(b.uploads[0]?.entryId, "turn-s1", "kept for the turn's account, which the server knows");
  assert.equal(await b.uploads[0]?.blob.text(), "v");
  assert.equal(b.keeper.state(), "off", "agreeing is for one performance only");
  assert.equal(b.states.at(-1), "off");
});

test("with the lyrics and score asked for, they go on the picture", async () => {
  const b = keeperBench();
  b.keeper.turn(turnOf("s1"));
  b.keeper.singer(fakeStream(["video", "audio"]));
  await b.keeper.request({ on: true, overlay: true });
  await b.keeper.playing();
  assert.equal(b.composed[0]?.parts.overlay?.(), b.overlayImage);
});

test("nothing is made without the singer's camera", async () => {
  const b = keeperBench();
  b.keeper.turn(turnOf("s1"));
  b.keeper.singer(fakeStream(["audio"]));
  await b.keeper.request({ on: true, overlay: false });
  await b.keeper.playing();
  assert.equal(b.composed.length, 0);
  assert.equal(await b.keeper.ended(), false);
});

test("withdrawing, skipping to the next turn, or a failed save keeps nothing and says so", async () => {
  const b = keeperBench();
  b.keeper.turn(turnOf("s1"));
  b.keeper.singer(fakeStream(["video", "audio"]));
  await b.keeper.request({ on: true, overlay: false });
  await b.keeper.playing();
  assert.equal(await b.keeper.request({ on: false, overlay: false }), "off");
  assert.equal(b.composed[0]?.stopped, 1, "the recording stopped");
  assert.equal(await b.keeper.ended(), false);
  assert.deepEqual(b.uploads, []);

  await b.keeper.request({ on: true, overlay: false });
  await b.keeper.playing();
  b.keeper.turn(turnOf("s2")); // the singer was skipped
  assert.equal(b.composed[1]?.stopped, 1);
  assert.equal(b.keeper.state(), "off");
  assert.equal(await b.keeper.ended(), false);

  b.keeper.singer(fakeStream(["video", "audio"]));
  await b.keeper.request({ on: true, overlay: false });
  await b.keeper.playing();
  b.failUploads();
  assert.equal(await b.keeper.ended(), false, "the score is saved either way; a missing video is not worth an error");
  assert.equal(b.keeper.state(), "off");
});

test("a singer who agrees after the song began, or whose camera arrives after, is recorded from then on", async () => {
  const b = keeperBench();
  b.keeper.turn(turnOf("s1"));
  b.keeper.singer(null);
  await b.keeper.playing(); // the TV player starts by itself: the song is already going when the phone joins
  b.keeper.singer(fakeStream(["audio"]));
  assert.equal(await b.keeper.request({ on: true, overlay: false }), "on");
  assert.equal(b.composed.length, 0, "no camera yet");
  b.keeper.singer(fakeStream(["video", "audio"]));
  await Promise.resolve();
  assert.equal(b.composed.length, 1, "the camera arrived: the recording begins");
  b.keeper.singer(fakeStream(["video", "audio"])); // the stream is renewed: it carries on
  await Promise.resolve();
  assert.equal(b.composed.length, 1);
  await b.keeper.ended();
  b.keeper.turn(turnOf("s2"));
  b.keeper.singer(fakeStream(["video", "audio"]));
  await b.keeper.request({ on: true, overlay: false });
  assert.equal(b.composed.length, 1, "the next song has not begun: nothing starts before it does");
});

test("a singer who agrees once the song is playing starts the video at once", async () => {
  const b = keeperBench();
  b.keeper.turn(turnOf("s1"));
  b.keeper.singer(fakeStream(["video", "audio"]));
  await b.keeper.playing();
  await b.keeper.request({ on: true, overlay: false });
  assert.equal(b.composed.length, 1);
  assert.equal(b.composed[0]?.started, 1);
});

test("the recording's voice goes through the same levelling and Voice level as the speakers", async () => {
  const b = bench();
  const voiced: MediaStream[] = [];
  const audio = b.env.makeAudio?.();
  assert.ok(audio);
  const voice = singer();
  const backing = fakeStream(["audio"]);
  const env: ComposerEnv = { ...b.env, makeAudio: () => ({ ...audio, connectVoice: (from) => void voiced.push(from) }) };
  await createPerformanceRecorder({ singer: voice, backing, overlay: null }, env).start();
  assert.deepEqual(voiced, [voice]);
  assert.deepEqual(b.connected.map((c) => c.from), [backing], "the backing stays as it is");
});

// What the TV does with the singer's video: where it goes (a box beside the song, or behind it, dimmed), the setting
// that chooses, and falling back to audio only whenever the video is off or fails.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createVideoController, nextVideoMode, parseVideoMode, type VideoLayout, type VideoView } from "../js/tv-video.js";
import { fakeStream } from "./fake-rtc.ts";

function setup(options: { initial?: string | null; stored?: string | null; play?: (stream: MediaStream | null) => Promise<void> } = {}) {
  const log: string[] = [];
  const layouts: VideoLayout[] = [];
  const written: string[] = [];
  const view: VideoView = {
    play: options.play ?? (async (stream) => void log.push(stream ? "play" : "clear")),
    layout: (layout) => void layouts.push(layout),
  };
  const video = createVideoController({ view, store: { read: () => options.stored ?? null, write: (v) => void written.push(v) }, initial: options.initial ?? null });
  return { video, log, layouts, written };
}

test("modes are named, unknown words are refused, and the setting cycles through all three", () => {
  assert.equal(parseVideoMode("background"), "background");
  assert.equal(parseVideoMode("box"), "box");
  assert.equal(parseVideoMode("off"), "off");
  assert.equal(parseVideoMode("full"), null);
  assert.equal(parseVideoMode(null), null);
  assert.deepEqual([nextVideoMode("box"), nextVideoMode("background"), nextVideoMode("off")], ["background", "off", "box"]);
});

test("the video shows in a box by default, and goes away when the stream does", async () => {
  const { video, log, layouts } = setup();
  assert.equal(video.mode(), "box");
  video.show(fakeStream(["audio", "video"]));
  assert.deepEqual(layouts.at(-1), "box");
  assert.deepEqual(log, ["play"]);
  video.show(null);
  assert.equal(layouts.at(-1), "hidden");
  assert.deepEqual(log, ["play", "clear"]);
});

test("the setting is the address's word first, then what was chosen last time", () => {
  assert.equal(setup({ initial: "background", stored: "off" }).video.mode(), "background");
  assert.equal(setup({ stored: "off" }).video.mode(), "off");
  assert.equal(setup({ initial: "nonsense", stored: "nonsense" }).video.mode(), "box");
});

test("changing the setting moves the video that is playing and is remembered", () => {
  const { video, layouts, written } = setup();
  video.show(fakeStream(["audio", "video"]));
  video.setMode("background");
  assert.equal(layouts.at(-1), "background");
  video.setMode("off");
  assert.equal(layouts.at(-1), "hidden");
  assert.deepEqual(written, ["background", "off"]);
  video.setMode("box"); // the stream is still there: it comes back
  assert.equal(layouts.at(-1), "box");
});

test("with video off nothing is played, though the stream is kept for when it is switched on", () => {
  const { video, log } = setup({ initial: "off" });
  video.show(fakeStream(["audio", "video"]));
  assert.deepEqual(log, []);
  video.setMode("box");
  assert.deepEqual(log, ["play"]);
});

test("a video that cannot play falls back to audio only, until the next stream", async () => {
  let fail = true;
  const { video, layouts } = setup({ play: () => (fail ? Promise.reject(new Error("blocked")) : Promise.resolve()) });
  video.show(fakeStream(["audio", "video"]));
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(layouts.at(-1), "hidden");
  fail = false;
  video.show(fakeStream(["audio", "video"]));
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(layouts.at(-1), "box");
});

test("a view that throws, or a failure the page reports, never breaks the song", () => {
  const throwing = setup({ play: () => { throw new Error("no video element"); } });
  assert.doesNotThrow(() => throwing.video.show(fakeStream(["audio", "video"])));
  assert.equal(throwing.layouts.at(-1), "hidden");
  const reported = setup();
  reported.video.show(fakeStream(["audio", "video"]));
  reported.video.failed(); // e.g. the video element's error event
  assert.equal(reported.layouts.at(-1), "hidden");
  reported.video.setMode("background"); // a setting change does not bring a broken video back
  assert.equal(reported.layouts.at(-1), "hidden");
});

test("the same stream shown again (its audio and video tracks each say so) is left playing", () => {
  const { video, log, layouts } = setup();
  const stream = fakeStream(["audio", "video"]);
  video.show(stream);
  video.show(stream);
  assert.deepEqual(log, ["play"]);
  assert.equal(layouts.at(-1), "box");
});

test("a play that was overtaken by a newer stream failing does not break the newer one", async () => {
  const rejects: ((error: Error) => void)[] = [];
  const { video, layouts } = setup({ play: (stream) => (stream ? new Promise<void>((_, reject) => void rejects.push(reject)) : Promise.resolve()) });
  video.show(fakeStream(["audio", "video"]));
  video.show(fakeStream(["audio", "video"]));
  rejects[0]?.(new Error("interrupted by a new load request"));
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(layouts.at(-1), "box");
});

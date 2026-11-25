import { test } from "node:test";
import assert from "node:assert/strict";
import { followClock, needsResync } from "../js/guide.js";
import { FakeMedia } from "./helpers.ts";

test("drift beyond the tolerance needs a resync", () => {
  assert.equal(needsResync(10, 10.05), false);
  assert.equal(needsResync(10, 10.2), true);
});

test("the guide follows play, pause, seek and rate, and stays paused while inactive", () => {
  const clock = new FakeMedia();
  const guide = new FakeMedia();
  const follower = followClock(clock.element, guide.element, true);

  clock.paused = false;
  clock.currentTime = 3;
  clock.emit("play");
  assert.equal(guide.paused, false);
  assert.equal(guide.currentTime, 3);

  clock.currentTime = 42;
  clock.emit("seeked");
  assert.equal(guide.currentTime, 42);

  clock.playbackRate = 0.75;
  clock.emit("ratechange");
  assert.equal(guide.playbackRate, 0.75);

  guide.currentTime = 42.03; // small drift is left alone
  clock.emit("timeupdate");
  assert.equal(guide.currentTime, 42.03);
  guide.currentTime = 41; // large drift is corrected
  clock.emit("timeupdate");
  assert.equal(guide.currentTime, 42);

  follower.setActive(false);
  assert.equal(guide.paused, true);
  follower.setActive(true);
  assert.equal(guide.paused, false);

  clock.paused = true;
  clock.emit("pause");
  assert.equal(guide.paused, true);

  follower.detach();
  clock.paused = false;
  clock.emit("play");
  assert.equal(guide.paused, true, "detached guides no longer follow");
});

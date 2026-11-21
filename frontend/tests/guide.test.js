import { test } from "node:test";
import assert from "node:assert/strict";
import { followClock, loadGuideVolume, needsResync, saveGuideVolume } from "../js/guide.js";

class FakeMedia {
  constructor() {
    this.currentTime = 0;
    this.paused = true;
    this.playbackRate = 1;
    this.volume = 1;
    this.listeners = {};
    this.plays = 0;
  }
  addEventListener(name, fn) { (this.listeners[name] ??= []).push(fn); }
  removeEventListener(name, fn) { this.listeners[name] = (this.listeners[name] ?? []).filter((f) => f !== fn); }
  emit(name) { for (const fn of this.listeners[name] ?? []) fn(); }
  play() { this.paused = false; this.plays++; return Promise.resolve(); }
  pause() { this.paused = true; }
}

function memoryStorage() {
  const data = new Map();
  return { getItem: (k) => (data.has(k) ? data.get(k) : null), setItem: (k, v) => data.set(k, v) };
}

test("volume is remembered and kept in range", () => {
  const storage = memoryStorage();
  assert.equal(loadGuideVolume(storage), 0);
  saveGuideVolume(0.35, storage);
  assert.equal(loadGuideVolume(storage), 0.35);
  saveGuideVolume(4, storage);
  assert.equal(loadGuideVolume(storage), 1);
  assert.equal(loadGuideVolume({ getItem() { throw new Error("blocked"); } }), 0);
});

test("drift beyond the tolerance needs a resync", () => {
  assert.equal(needsResync(10, 10.05), false);
  assert.equal(needsResync(10, 10.2), true);
});

test("the guide follows play, pause, seek and rate, and stays silent at volume 0", () => {
  const clock = new FakeMedia();
  const guide = new FakeMedia();
  const follower = followClock(clock, guide, 0.5);

  clock.paused = false;
  clock.currentTime = 3;
  clock.emit("play");
  assert.equal(guide.paused, false);
  assert.equal(guide.currentTime, 3);
  assert.equal(guide.volume, 0.5);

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

  follower.setVolume(0);
  assert.equal(guide.paused, true);
  follower.setVolume(0.2);
  assert.equal(guide.paused, false);

  clock.paused = true;
  clock.emit("pause");
  assert.equal(guide.paused, true);

  follower.detach();
  clock.paused = false;
  clock.emit("play");
  assert.equal(guide.paused, true, "detached guides no longer follow");
});

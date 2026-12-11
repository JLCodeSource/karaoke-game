import { test } from "node:test";
import assert from "node:assert/strict";
import { loadLyricContrast, loadLyricSize, saveLyricContrast, saveLyricSize } from "../js/lyric-display.js";
import { memoryStorage, storageWith } from "./helpers.ts";

const broken = storageWith({
  getItem: () => {
    throw new Error("SecurityError");
  },
  setItem: () => {
    throw new Error("QuotaExceededError");
  },
});

test("the lyrics' size is normal by default and the choice is remembered in this browser", () => {
  const storage = memoryStorage();
  assert.equal(loadLyricSize(storage), "normal");
  saveLyricSize("huge", storage);
  assert.equal(loadLyricSize(storage), "huge");
  assert.equal(loadLyricSize(memoryStorage()), "normal", "kept per browser");
  saveLyricSize("normal", storage);
  assert.equal(loadLyricSize(storage), "normal");
});

test("the lyrics' contrast is normal by default and the choice is remembered in this browser", () => {
  const storage = memoryStorage();
  assert.equal(loadLyricContrast(storage), "normal");
  saveLyricContrast("high", storage);
  assert.equal(loadLyricContrast(storage), "high");
  assert.equal(loadLyricContrast(memoryStorage()), "normal", "kept per browser");
});

test("a stored value that is not a choice, or storage that fails, gives the default and breaks nothing", () => {
  assert.equal(loadLyricSize(memoryStorage({ "karaoke.lyric-size": "gigantic" })), "normal");
  assert.equal(loadLyricContrast(memoryStorage({ "karaoke.lyric-contrast": "" })), "normal");
  assert.equal(loadLyricSize(broken), "normal");
  assert.equal(loadLyricSize(undefined), "normal");
  assert.doesNotThrow(() => saveLyricSize("large", broken));
  assert.doesNotThrow(() => saveLyricContrast("high", broken));
});

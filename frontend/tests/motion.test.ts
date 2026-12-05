import { test } from "node:test";
import assert from "node:assert/strict";
import { loadLowMotion, saveLowMotion } from "../js/motion.js";
import { memoryStorage, storageWith } from "./helpers.ts";

const broken = storageWith({
  getItem: () => {
    throw new Error("SecurityError");
  },
  setItem: () => {
    throw new Error("QuotaExceededError");
  },
});

test("low motion is off by default and the choice is remembered", () => {
  const storage = memoryStorage();
  assert.equal(loadLowMotion(storage), false);
  saveLowMotion(true, storage);
  assert.equal(loadLowMotion(storage), true);
  assert.equal(loadLowMotion(memoryStorage()), false, "kept per browser");
  saveLowMotion(false, storage);
  assert.equal(loadLowMotion(storage), false);
  assert.equal(loadLowMotion(undefined), false);
  assert.doesNotThrow(() => saveLowMotion(true, broken));
});

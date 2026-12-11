import { test } from "node:test";
import assert from "node:assert/strict";
import { controlsFor, findMissingWords, type FindRun, type FindStatus } from "../js/find-missing.js";

const run = (fields: Partial<FindRun> = {}): FindRun => ({ state: "running", queued: 120, done: 30, found: 20, not_found: 8, failed: 2, remaining: 90, paused_until: null, ...fields });

test("a running job says how far it is, and when it is pausing between batches", () => {
  assert.equal(findMissingWords(run()), "Finding what's missing: 30 of 120 done, 20 found, 2 failed, 90 left.");
  assert.equal(findMissingWords(run({ failed: 0, paused_until: "2030-01-01T00:00:00+00:00" })), "Finding what's missing: 30 of 120 done, 20 found, 90 left. Pausing between batches.");
});

test("a cancelled or finished job says what became of it", () => {
  assert.equal(findMissingWords(run({ state: "cancelled" })), "Cancelled with 90 left: 20 found, 2 failed.");
  assert.equal(findMissingWords(run({ state: "done", done: 120, remaining: 0, found: 100, not_found: 18 })), "Done: 100 found, 18 not found, 2 failed.");
  assert.equal(findMissingWords(run({ state: "done", queued: 0, done: 0, found: 0, not_found: 0, failed: 0, remaining: 0 })), "Nothing is missing.");
});

test("only a host gets buttons, and only the ones that can do something", () => {
  const status = (fields: Partial<FindRun> | null, online = true): FindStatus => ({ online, run: fields ? run(fields) : null });
  assert.deepEqual(controlsFor(status(null), true), { find: true, cancel: false, resume: false });
  assert.deepEqual(controlsFor(status({}), true), { find: false, cancel: true, resume: false });
  assert.deepEqual(controlsFor(status({ state: "cancelled" }), true), { find: true, cancel: false, resume: true });
  assert.deepEqual(controlsFor(status({ state: "done", remaining: 0, failed: 2 }), true), { find: true, cancel: false, resume: true });
  assert.deepEqual(controlsFor(status({ state: "done", remaining: 0, failed: 0 }), true), { find: true, cancel: false, resume: false });
  assert.deepEqual(controlsFor(status({ state: "cancelled" }, false), true), { find: false, cancel: false, resume: false });
  assert.deepEqual(controlsFor(status({}), false), { find: false, cancel: false, resume: false });
});

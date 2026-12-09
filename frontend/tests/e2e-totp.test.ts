import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { freshCode, totp } from "../e2e/harness/totp.mjs";

const SECRET = "JBSWY3DPEHPK3PXP";
const STEP_MS = 30_000;

function clockAt(ms: number) {
  const clock = { ms, slept: [] as number[] };
  return {
    clock,
    now: () => clock.ms,
    sleep: async (wait: number) => {
      clock.slept.push(wait);
      clock.ms += wait;
    },
  };
}

function withStateFile(body: (stateFile: string) => Promise<void>) {
  const dir = mkdtempSync(join(tmpdir(), "totp-test-"));
  return body(join(dir, "last-step")).finally(() => rmSync(dir, { recursive: true, force: true }));
}

test("a first code uses the current step without waiting", () =>
  withStateFile(async (stateFile) => {
    const { clock, now, sleep } = clockAt(100 * STEP_MS + 5_000);
    assert.equal(await freshCode(SECRET, { now, sleep, stateFile }), totp(SECRET, 100));
    assert.deepEqual(clock.slept, []);
  }));

test("a spent step is never reused, even by a restarted worker", () =>
  withStateFile(async (stateFile) => {
    const first = clockAt(100 * STEP_MS + 5_000);
    await freshCode(SECRET, { now: first.now, sleep: first.sleep, stateFile });
    // A restarted worker has no memory of the first call, only the shared file.
    const second = clockAt(100 * STEP_MS + 10_000);
    const code = await freshCode(SECRET, { now: second.now, sleep: second.sleep, stateFile });
    assert.equal(code, totp(SECRET, 101));
    assert.equal(second.clock.slept.length, 1);
    assert.ok(second.clock.ms >= 101 * STEP_MS, "waited until the next step began");
  }));

test("a later step needs no wait", () =>
  withStateFile(async (stateFile) => {
    const a = clockAt(100 * STEP_MS);
    await freshCode(SECRET, { now: a.now, sleep: a.sleep, stateFile });
    const b = clockAt(102 * STEP_MS + 1);
    assert.equal(await freshCode(SECRET, { now: b.now, sleep: b.sleep, stateFile }), totp(SECRET, 102));
    assert.deepEqual(b.clock.slept, []);
  }));

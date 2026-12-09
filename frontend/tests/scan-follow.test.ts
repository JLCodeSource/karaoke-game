import assert from "node:assert/strict";
import { test } from "node:test";
import type { ScanJob } from "../js/music.ts";
import { SCAN_POLL_MS } from "../js/music.ts";
import { followScan, type ScanFollower } from "../js/scan-follow.ts";

const job = (over: Partial<ScanJob> = {}): ScanJob => ({
  job_id: "j1",
  state: "running",
  total: 10,
  processed: 4,
  counts: { added: 0, updated: 0, unchanged: 0, removed: 0 },
  ...over,
});

/** A follower that records what it was shown and what was scheduled; `replies` are the polls' answers, in order. */
function harness(replies: (ScanJob | number)[]) {
  const seen = { status: [] as string[], done: [] as ScanJob[], waits: [] as number[], polled: [] as string[] };
  const later: (() => void)[] = [];
  const follower: ScanFollower = {
    status: (text) => void seen.status.push(text),
    done: (ended) => void seen.done.push(ended),
    schedule: (again, ms) => {
      seen.waits.push(ms);
      later.push(again);
    },
    fetchImpl: (async (url: string) => {
      seen.polled.push(url);
      const next = replies.shift();
      if (typeof next === "number") return new Response(JSON.stringify({ detail: "no such scan" }), { status: next });
      return new Response(JSON.stringify(next), { status: 200 });
    }) as typeof fetch,
  };
  const tick = async (): Promise<void> => {
    later.shift()?.();
    await new Promise((resolve) => setImmediate(resolve));
  };
  return { seen, follower, tick };
}

test("a running scan shows its progress and is looked at again after the poll interval", async () => {
  const { seen, follower, tick } = harness([job({ processed: 8 }), job({ state: "done", counts: { added: 2, updated: 0, unchanged: 8, removed: 0 } })]);
  followScan(job(), follower);
  assert.deepEqual(seen.status, ["Scanning: 4 of 10 files…"]);
  assert.deepEqual(seen.waits, [SCAN_POLL_MS]);
  assert.deepEqual(seen.done, []);
  await tick();
  assert.deepEqual(seen.polled, ["/api/v1/music/scan/j1"]);
  assert.equal(seen.status.at(-1), "Scanning: 8 of 10 files…");
  await tick();
  assert.equal(seen.status.at(-1), "Scan finished: 2 new, 8 unchanged");
  assert.equal(seen.done.length, 1);
  assert.equal(seen.waits.length, 2, "no third look once it is done");
});

test("a scan that has already ended is shown once and handed over without polling", () => {
  const { seen, follower } = harness([]);
  followScan(job({ state: "failed", error: "disk gone" }), follower);
  assert.deepEqual(seen.status, ["Scan failed: disk gone"]);
  assert.equal(seen.done.length, 1);
  assert.deepEqual(seen.waits, []);
});

test("a poll the server refuses shows its reason and stops polling", async () => {
  const { seen, follower, tick } = harness([404]);
  followScan(job(), follower);
  await tick();
  assert.equal(seen.status.at(-1), "no such scan");
  assert.deepEqual(seen.done, []);
  assert.equal(seen.waits.length, 1);
});

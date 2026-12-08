import { test } from "node:test";
import assert from "node:assert/strict";
import { fetchStub, reply } from "./helpers.ts";
import { joinDesk, watchDesk, type DeskState } from "../js/tv-desk.js";

class FakeSource {
  static last: FakeSource;
  listeners: Record<string, (event: { data: string }) => void> = {};
  closed = false;
  url: string;
  constructor(url: string) {
    this.url = url;
    FakeSource.last = this;
  }
  addEventListener(name: string, fn: (event: { data: string }) => void): void {
    this.listeners[name] = fn;
  }
  close(): void {
    this.closed = true;
  }
}
const source = FakeSource as unknown as typeof EventSource;

test("the TV hears the desk's state from the event stream", () => {
  const seen: DeskState[] = [];
  watchDesk((state) => seen.push(state), { EventSourceImpl: source, base: "http://tv.test" });
  assert.equal(FakeSource.last.url, "http://tv.test/api/v1/tv/events");
  FakeSource.last.listeners["tv"]?.({ data: '{"remotes":2,"mic":3}' });
  assert.deepEqual(seen, [{ remotes: 2, mic: 3 }]);
});

test("a state that is not a pair of whole numbers is ignored", () => {
  const seen: DeskState[] = [];
  watchDesk((state) => seen.push(state), { EventSourceImpl: source });
  for (const data of ["nonsense", "null", '{"remotes":"2","mic":0}', '{"remotes":-1,"mic":0}', '{"remotes":1}']) FakeSource.last.listeners["tv"]?.({ data });
  assert.deepEqual(seen, []);
});

test("stopping the watch closes the stream, and a browser with no event streams just does nothing", () => {
  const stop = watchDesk(() => {}, { EventSourceImpl: source });
  stop();
  assert.equal(FakeSource.last.closed, true);
  assert.doesNotThrow(() => watchDesk(() => {}, { EventSourceImpl: null })());
});

/** A seat at the desk whose requests and timers the test can see. */
function seat() {
  const calls: string[] = [];
  const timers = new Map<number, { fn: () => void; ms: number }>();
  let next = 0;
  let failing = false;
  const fetchImpl = fetchStub((url, init) => {
    calls.push(`${init?.method ?? "GET"} ${url}`);
    if (failing) throw new Error("offline");
    return reply({}, { status: 204 });
  });
  const desk = joinDesk({
    base: "",
    fetchImpl,
    makeId: () => "remote-abcdef12",
    setTimer: (fn, ms) => (timers.set(++next, { fn, ms }), next),
    clearTimer: (handle) => void timers.delete(handle as number),
  });
  return { desk, calls, timers, fail: () => void (failing = true) };
}

test("a remote says it is at the desk at once and keeps saying so", async () => {
  const { calls, timers } = seat();
  await Promise.resolve();
  assert.deepEqual(calls, ["PUT /api/v1/tv/remotes/remote-abcdef12"]);
  const [beat] = [...timers.values()];
  assert.ok(beat && beat.ms > 0 && beat.ms < 45_000, "beats more often than the desk's 45 s memory");
  beat.fn();
  assert.equal(calls.length, 2);
});

test("asking for a mic posts to the desk", async () => {
  const { desk, calls } = seat();
  await desk.askMic();
  assert.ok(calls.includes("POST /api/v1/tv/mic"));
});

test("leaving tells the desk and stops the beats", async () => {
  const { desk, calls, timers } = seat();
  await desk.leave();
  assert.ok(calls.includes("DELETE /api/v1/tv/remotes/remote-abcdef12"));
  assert.equal(timers.size, 0);
});

test("a desk that cannot be reached does not break the remote", async () => {
  const { desk, fail } = seat();
  fail();
  await assert.doesNotReject(desk.askMic());
  await assert.doesNotReject(desk.leave());
});

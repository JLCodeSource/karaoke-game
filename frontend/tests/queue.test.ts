import { test } from "node:test";
import assert from "node:assert/strict";
import { reply } from "./helpers.ts";
import { MAX_SINGERS, QueueUnavailable, createQueueClient, describeSingers, describeTurn, nextWaiting, parseSingers, turnUrl, type Turn } from "../js/queue.js";

test("singer names from what people type: commas, & or 'and'; blank means anyone", () => {
  assert.deepEqual(parseSingers(" Ann ,bob & Cat and  Dee "), ["Ann", "bob", "Cat", "Dee"]);
  assert.deepEqual(parseSingers("Ann, ann"), ["Ann"]);
  assert.deepEqual(parseSingers(""), []);
  assert.deepEqual(parseSingers("Sandy"), ["Sandy"], "'and' inside a name is not a separator");
  assert.equal(parseSingers("a,b,c,d,e,f").length, MAX_SINGERS);
});

test("describing who sings", () => {
  assert.equal(describeSingers([]), "Anyone");
  assert.equal(describeSingers(["Ann"]), "Ann");
  assert.equal(describeSingers(["Ann", "Bob"]), "Ann & Bob");
  assert.equal(describeSingers(["Ann", "Bob", "Cat"]), "Ann, Bob & Cat");
  assert.equal(describeTurn({ singers: [], title: "Paper Lanterns" }), "Anyone - Paper Lanterns");
});

test("the player URL carries the singers, and none for an open turn", () => {
  assert.equal(turnUrl({ song_id: "s1", singers: ["Ann", "Bob"] }), "?id=s1&singer=Ann+%26+Bob&queue=1");
  assert.equal(turnUrl({ song_id: "s1", singers: [] }), "?id=s1&queue=1");
});

test("the player URL carries a debug flag along, and nothing when there is none", () => {
  assert.equal(turnUrl({ song_id: "s1", singers: [] }, "pitch"), "?id=s1&queue=1&debug=pitch");
  assert.equal(turnUrl({ song_id: "s1", singers: [] }, null), "?id=s1&queue=1");
});

test("the next waiting turn skips the one being sung", () => {
  const turn = (status: string, title: string): Turn => ({ entry_id: title, song_id: title, title, status });
  assert.equal(nextWaiting([turn("singing", "a"), turn("waiting", "b")])?.title, "b");
  assert.equal(nextWaiting([turn("singing", "a")]), null);
});

function fakeFetch(responses: [number, unknown][]): { impl: typeof fetch; calls: { url: string; method: string; body: unknown }[] } {
  const calls: { url: string; method: string; body: unknown }[] = [];
  const impl: typeof fetch = async (url, init) => {
    calls.push({ url: String(url), method: init?.method ?? "GET", body: init?.body ? JSON.parse(String(init.body)) : undefined });
    const [status, json] = responses.shift() ?? [200, {}];
    return reply(json, { status });
  };
  return { impl, calls };
}

test("the client speaks the queue API", async () => {
  const { impl, calls } = fakeFetch([
    [200, { version: 1, turns: [] }],
    [201, { entry_id: "e1" }],
    [204, null],
    [204, null],
    [200, { turn: { entry_id: "e1" } }],
  ]);
  const q = createQueueClient({ fetchImpl: impl, EventSourceImpl: null });
  assert.deepEqual(await q.list(), { version: 1, turns: [] });
  assert.deepEqual(await q.add("s1", ["Ann"], { fair: true }), { entry_id: "e1" });
  assert.equal(await q.move("e1", -1), null);
  assert.equal(await q.remove("e1"), null);
  assert.deepEqual(await q.next(), { entry_id: "e1" });
  assert.deepEqual(
    calls.map((c) => [c.method, c.url]),
    [
      ["GET", "/api/v1/queue"],
      ["POST", "/api/v1/queue"],
      ["POST", "/api/v1/queue/e1/move"],
      ["DELETE", "/api/v1/queue/e1"],
      ["POST", "/api/v1/queue/next"],
    ],
  );
  assert.deepEqual(calls[1]?.body, { song_id: "s1", singers: ["Ann"], fair: true });
  assert.deepEqual(calls[2]?.body, { by: -1 });
});

test("errors: no database, and the server's own message", async () => {
  const q = createQueueClient({ fetchImpl: fakeFetch([[503, {}], [409, { detail: "Song is not ready to sing (processing)" }]]).impl });
  await assert.rejects(q.list(), QueueUnavailable);
  await assert.rejects(q.add("s1", []), /not ready to sing/);
});

test("subscribing listens for queue events and can stop", () => {
  const made: FakeSource[] = [];
  class FakeSource {
    url: string;
    listeners: Record<string, () => void> = {};
    closed = false;
    constructor(url: string) {
      this.url = url;
      made.push(this);
    }
    addEventListener(name: string, fn: () => void): void {
      this.listeners[name] = fn;
    }
    close(): void {
      this.closed = true;
    }
  }
  let changes = 0;
  const stop = createQueueClient({ EventSourceImpl: FakeSource as unknown as typeof EventSource }).subscribe(() => changes++);
  assert.equal(made[0]?.url, "/api/v1/queue/events");
  made[0]?.listeners["queue"]?.();
  assert.equal(changes, 1);
  stop();
  assert.equal(made[0]?.closed, true);
  assert.doesNotThrow(() => createQueueClient({ EventSourceImpl: null }).subscribe(() => {})());
});

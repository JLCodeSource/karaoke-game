import { test } from "node:test";
import assert from "node:assert/strict";
import { MAX_ENTRIES, countBySinger, enqueue, loadQueue, move, removeAt, saveQueue, takeNext, turnUrl } from "../js/queue.js";

const lanterns = { songId: "s1", title: "Paper Lanterns" };
const orbit = { songId: "s2", title: "Quiet Orbit" };

function memoryStorage() {
  const data = new Map();
  return { getItem: (k) => (data.has(k) ? data.get(k) : null), setItem: (k, v) => data.set(k, v), data };
}

test("turns are added in order, with tidy names", () => {
  let q = enqueue([], { singer: "  Ann ", ...lanterns });
  q = enqueue(q, { singer: "", ...orbit });
  assert.deepEqual(q.map((t) => t.singer), ["Ann", "Singer"]);
  assert.deepEqual(q.map((t) => t.songId), ["s1", "s2"]);
});

test("the queue has a limit", () => {
  let q = [];
  for (let i = 0; i < MAX_ENTRIES + 5; i++) q = enqueue(q, { singer: "A", ...lanterns });
  assert.equal(q.length, MAX_ENTRIES);
});

test("move and remove", () => {
  const q = ["A", "B", "C"].map((singer) => ({ singer, ...lanterns }));
  assert.deepEqual(move(q, 2, -1).map((t) => t.singer), ["A", "C", "B"]);
  assert.deepEqual(move(q, 0, -1), q);
  assert.deepEqual(move(q, 2, 1), q);
  assert.deepEqual(removeAt(q, 1).map((t) => t.singer), ["A", "C"]);
  assert.equal(q.length, 3, "the original is not changed");
});

test("taking the next turn", () => {
  const q = enqueue(enqueue([], { singer: "Ann", ...lanterns }), { singer: "Bob", ...orbit });
  const [turn, rest] = takeNext(q);
  assert.equal(turn.singer, "Ann");
  assert.deepEqual(rest.map((t) => t.singer), ["Bob"]);
  assert.deepEqual(takeNext([]), [null, []]);
});

test("the player URL carries the singer", () => {
  assert.equal(turnUrl({ singer: "Ann Lee", songId: "s1", title: "x" }), "?id=s1&singer=Ann+Lee&queue=1");
});

test("turns per singer", () => {
  const q = [{ singer: "A", ...lanterns }, { singer: "B", ...lanterns }, { singer: "A", ...orbit }];
  assert.deepEqual([...countBySinger(q)], [["A", 2], ["B", 1]]);
});

test("stored and loaded; junk and broken storage are tolerated", () => {
  const s = memoryStorage();
  saveQueue(enqueue([], { singer: "Ann", ...lanterns }), s);
  assert.equal(loadQueue(s)[0].singer, "Ann");
  s.data.set("singerQueue", "nope");
  assert.deepEqual(loadQueue(s), []);
  s.data.set("singerQueue", JSON.stringify([{ singer: "x" }, { singer: "y", ...orbit }]));
  assert.deepEqual(loadQueue(s).map((t) => t.singer), ["y"]);
  assert.deepEqual(loadQueue({ getItem() { throw new Error("no"); } }), []);
});

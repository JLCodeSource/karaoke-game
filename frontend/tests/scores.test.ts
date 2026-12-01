import { test } from "node:test";
import assert from "node:assert/strict";
import { KEEP, cleanName, loadBoard, loadSingerName, recordScore, saveSingerName } from "../js/scores.js";
import { brokenStorage, memoryStorage } from "./helpers.ts";

test("scores are kept best first, per song", () => {
  const s = memoryStorage();
  recordScore("a", { name: "Ann", score: 60, at: 1 }, s);
  recordScore("a", { name: "Bob", score: 80, at: 2 }, s);
  recordScore("b", { name: "Cat", score: 99, at: 3 }, s);
  assert.deepEqual(loadBoard("a", s).map((e) => e.name), ["Bob", "Ann"]);
  assert.deepEqual(loadBoard("b", s).map((e) => e.name), ["Cat"]);
});

test("rank, best and personal best", () => {
  const s = memoryStorage();
  const first = recordScore("a", { name: "Ann", score: 50, at: 1 }, s);
  assert.deepEqual([first.rank, first.best, first.personalBest], [1, true, false]); // a first score is not a "personal best"
  const lower = recordScore("a", { name: "Bob", score: 40, at: 2 }, s);
  assert.deepEqual([lower.rank, lower.best], [2, false]);
  const better = recordScore("a", { name: "ann", score: 70, at: 3 }, s); // names match ignoring case
  assert.deepEqual([better.rank, better.best, better.personalBest], [1, true, true]);
});

test("ties keep the earlier score ahead, and scores are rounded", () => {
  const s = memoryStorage();
  recordScore("a", { name: "Ann", score: 70.4, at: 1 }, s);
  const tie = recordScore("a", { name: "Bob", score: 69.6, at: 2 }, s);
  assert.equal(tie.rank, 2);
  assert.deepEqual(loadBoard("a", s).map((e) => e.score), [70, 70]);
});

test("only the best KEEP are kept; a score that misses the list has no rank", () => {
  const s = memoryStorage();
  for (let i = 0; i < KEEP; i++) recordScore("a", { name: `S${i}`, score: 50 + i, at: i }, s);
  const low = recordScore("a", { name: "Low", score: 1, at: 99 }, s);
  assert.equal(low.rank, null);
  assert.equal(loadBoard("a", s).length, KEEP);
});

test("names are tidied", () => {
  assert.equal(cleanName("  Ann   Lee "), "Ann Lee");
  assert.equal(cleanName(""), "Singer");
  assert.equal(cleanName("x".repeat(40)).length, 24);
});

test("the singer's name is remembered; broken storage never throws", () => {
  const s = memoryStorage();
  assert.equal(loadSingerName(s), "");
  saveSingerName("Ann", s);
  assert.equal(loadSingerName(s), "Ann");
  const broken = brokenStorage;
  assert.deepEqual(loadBoard("a", broken), []);
  assert.equal(recordScore("a", { name: "Ann", score: 10 }, broken).rank, 1);
  s.data.set("scores:c", "not json");
  assert.deepEqual(loadBoard("c", s), []);
});

test("a performance keeps its judgement tally on the board", () => {
  const s = memoryStorage();
  const judgements = { perfect: 5, great: 3, good: 2, miss: 1 };
  recordScore("a", { name: "Ann", score: 60, at: 1, judgements }, s);
  recordScore("a", { name: "Bob", score: 50, at: 2 }, s);
  const [ann, bob] = loadBoard("a", s);
  assert.deepEqual(ann?.judgements, judgements);
  assert.equal(bob !== undefined && "judgements" in bob, false); // an older or tally-less entry has no such field
});

test("a malformed tally on a stored entry is dropped, the entry kept", () => {
  const s = memoryStorage({
    "scores:a": JSON.stringify([
      { name: "Ann", score: 60, at: 1, judgements: { perfect: "lots", great: 1 } },
      { name: "Bob", score: 50, at: 2, judgements: { perfect: 1, great: 2, good: 3, miss: 4 } },
    ]),
  });
  const [ann, bob] = loadBoard("a", s);
  assert.equal(ann?.name, "Ann");
  assert.equal(ann !== undefined && "judgements" in ann, false);
  assert.deepEqual(bob?.judgements, { perfect: 1, great: 2, good: 3, miss: 4 });
});

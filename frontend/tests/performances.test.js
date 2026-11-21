import { test } from "node:test";
import assert from "node:assert/strict";
import { describeSaved, saveResult, songBoard } from "../js/performances.js";

test("ordinals and personal bests", () => {
  assert.equal(describeSaved({ rank: 1, personal_best: true }), "New personal best - 1st on this song");
  assert.equal(describeSaved({ rank: 2, personal_best: false }), "2nd on this song");
  assert.equal(describeSaved({ rank: 13, personal_best: false }), "13th on this song");
  assert.equal(describeSaved({ rank: 22, personal_best: false }), "22nd on this song");
});

test("saving posts the result with the cookie; the board is read, or empty on trouble", async () => {
  const calls = [];
  const ok = async (url, init) => (calls.push([url, init]), { ok: true, json: async () => ({ rank: 1, entries: [{ name: "Ann" }] }) });
  await saveResult("s1", 80, { counts: {} }, { fetchImpl: ok });
  assert.equal(calls[0][0], "/api/v1/performances");
  assert.deepEqual(JSON.parse(calls[0][1].body), { song_id: "s1", score: 80, details: { counts: {} } });
  assert.equal(calls[0][1].credentials, "same-origin");
  assert.deepEqual(await songBoard("s1", { fetchImpl: ok }), [{ name: "Ann" }]);
  assert.deepEqual(await songBoard("s1", { fetchImpl: async () => ({ ok: false }) }), []);
  await assert.rejects(saveResult("s1", 80, {}, { fetchImpl: async () => ({ ok: false, status: 401 }) }), /401/);
});

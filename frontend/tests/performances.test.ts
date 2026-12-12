import { test } from "node:test";
import assert from "node:assert/strict";
import { fetchStub, memoryStorage, reply } from "./helpers.ts";
import { claimGuestScores, describeSaved, saveGuestResult, saveResult, saveTurnResult, songBoard } from "../js/performances.js";

test("ordinals and personal bests", () => {
  assert.equal(describeSaved({ rank: 1, personal_best: true }), "New personal best - 1st on this song");
  assert.equal(describeSaved({ rank: 2, personal_best: false }), "2nd on this song");
  assert.equal(describeSaved({ rank: 13, personal_best: false }), "13th on this song");
  assert.equal(describeSaved({ rank: 22, personal_best: false }), "22nd on this song");
});

test("saving posts the result with the cookie; the board is read, or empty on trouble", async () => {
  const calls: [string, RequestInit | undefined][] = [];
  const ok = fetchStub((url, init) => (calls.push([url, init]), reply({ rank: 1, entries: [{ name: "Ann" }] })));
  await saveResult("s1", 80, { counts: {} }, { fetchImpl: ok });
  assert.equal(calls[0]?.[0], "/api/v1/performances");
  assert.deepEqual(JSON.parse(String(calls[0]?.[1]?.body)), { song_id: "s1", score: 80, details: { counts: {} } });
  assert.equal(calls[0]?.[1]?.credentials, "same-origin");
  assert.deepEqual(await songBoard("s1", { fetchImpl: ok }), [{ name: "Ann" }]);
  assert.deepEqual(await songBoard("s1", { fetchImpl: fetchStub(() => reply({}, { status: 500 })) }), []);
  await assert.rejects(saveResult("s1", 80, {}, { fetchImpl: fetchStub(() => reply({}, { status: 401 })) }), /401/);
});

test("a guest's scores share one claim token, which a later sign-in claims once", async () => {
  const storage = memoryStorage();
  const bodies: [string, Record<string, unknown>][] = [];
  const server = fetchStub((url, init) => {
    const body = JSON.parse(String(init?.body)) as Record<string, unknown>;
    bodies.push([url, body]);
    return reply(url.endsWith("claim") ? { claimed: 2 } : { claim_token: "t".repeat(24) });
  });
  assert.equal(await claimGuestScores({ fetchImpl: server, storage }), 0, "nothing to claim yet: no request");
  assert.equal(bodies.length, 0);
  await saveGuestResult("Dee", "s1", 70, {}, { fetchImpl: server, storage });
  await saveGuestResult("Dee", "s2", 80, {}, { fetchImpl: server, storage });
  assert.equal(bodies[0]?.[1]["claim_token"], undefined);
  assert.equal(bodies[1]?.[1]["claim_token"], "t".repeat(24));
  assert.equal(await claimGuestScores({ fetchImpl: server, storage }), 2);
  assert.equal(storage.getItem("karaoke.guest"), null, "forgotten once claimed");
  const refused = fetchStub(() => reply({}, { status: 500 }));
  await saveGuestResult("Dee", "s1", 70, {}, { fetchImpl: server, storage });
  assert.equal(await claimGuestScores({ fetchImpl: refused, storage }), 0);
  assert.notEqual(storage.getItem("karaoke.guest"), null, "kept to try again");
});

test("the TV saves a turn's result for the turn, and the server says whose it became", async () => {
  const calls: [string, RequestInit | undefined][] = [];
  const saved = [{ name: "Ann", player: true }, { name: "Cal", player: false }];
  const server = fetchStub((url, init) => (calls.push([url, init]), reply({ saved }, { status: 201 })));
  assert.deepEqual(await saveTurnResult("e/1", 80, { combo: { best: 4 } }, { fetchImpl: server }), saved);
  assert.equal(calls[0]?.[0], "/api/v1/queue/e%2F1/result");
  assert.equal(calls[0]?.[1]?.method, "POST");
  assert.deepEqual(JSON.parse(String(calls[0]?.[1]?.body)), { score: 80, details: { combo: { best: 4 } } });
  const second = { name: "Bo", score: 35, details: {} };
  await saveTurnResult("e1", 80, {}, { fetchImpl: server, second });
  assert.deepEqual(JSON.parse(String(calls.at(-1)?.[1]?.body)), { score: 80, details: {}, second });
  await assert.rejects(saveTurnResult("e1", 80, {}, { fetchImpl: fetchStub(() => reply({}, { status: 409 })) }), /409/);
});

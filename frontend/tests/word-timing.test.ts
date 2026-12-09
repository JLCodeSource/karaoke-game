import { test } from "node:test";
import assert from "node:assert/strict";
import { fetchWordTiming, describeWordTiming, wordTimingOutcome } from "../js/word-timing.js";
import { fetchStub, reply } from "./helpers.ts";

test("asks the server for the song's word timing on the host's session, with no key header", async () => {
  const calls: [string, string | undefined, string | null][] = [];
  const fetchImpl = fetchStub((url, init) => (calls.push([url, init?.method, new Headers(init?.headers).get("X-API-Key")]), reply({ record_id: 7, fit: "synced", lines: 12, words: 80 })));
  const result = await fetchWordTiming("song/1", { host: true, fetchImpl });
  assert.deepEqual(result, { record_id: 7, fit: "synced", lines: 12, words: 80 });
  assert.deepEqual(calls, [["/api/v1/songs/song%2F1/lrclib-words", "POST", null]]);
});

test("without a host session no request is sent, and the error says to sign in as a host", async () => {
  const fetchImpl = fetchStub(() => assert.fail("must not ask"));
  await assert.rejects(fetchWordTiming("s", { fetchImpl }), /^Error: Sign in as a host to get word timing\.$/);
});

test("a host session the server refuses says to sign in again", async () => {
  await assert.rejects(fetchWordTiming("s", { host: true, fetchImpl: fetchStub(() => reply({}, { status: 401 })) }), /^Error: Sign in again as a host to do this\.$/);
});

test("each refusal is put in words", async () => {
  const failing = (status: number, body: unknown = {}) => ({ host: true, fetchImpl: fetchStub(() => reply(body, { status })) });
  await assert.rejects(fetchWordTiming("s", failing(404, { detail: "Song not found" })), /LRCLIB has no word timing/);
  await assert.rejects(fetchWordTiming("s", failing(503, { detail: "Online lookups are switched off (ENRICH_ONLINE=0)" })), /switched off/);
  await assert.rejects(fetchWordTiming("s", failing(503)), /Could not get word timing \(503\)/);
  await assert.rejects(fetchWordTiming("s", failing(500, { detail: ["odd"] })), /Could not get word timing \(500\)/);
});

test("what was found, in words", () => {
  assert.equal(describeWordTiming({ record_id: 7, fit: "synced", lines: 12, words: 80 }), "Word timing found: 80 words in 12 lines.");
  assert.equal(
    describeWordTiming({ record_id: null, fit: "approx", lines: 1, words: 1 }),
    "Word timing found: 1 word in 1 line - timing may be a little off.",
  );
});

test("the button's outcome is a message, never a throw", async () => {
  const good = fetchStub(() => reply({ record_id: 7, fit: "synced", lines: 2, words: 5 }));
  assert.deepEqual(await wordTimingOutcome("s", { host: true, fetchImpl: good }), { ok: true, message: "Word timing found: 5 words in 2 lines." });
  const none = fetchStub(() => reply({}, { status: 404 }));
  assert.deepEqual(await wordTimingOutcome("s", { host: true, fetchImpl: none }), { ok: false, message: "LRCLIB has no word timing for this song." });
  const broken: typeof fetch = async () => {
    throw "offline";
  };
  assert.deepEqual(await wordTimingOutcome("s", { host: true, fetchImpl: broken }), { ok: false, message: "offline" });
});

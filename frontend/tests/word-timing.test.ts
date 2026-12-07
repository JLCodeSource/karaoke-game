import { test } from "node:test";
import assert from "node:assert/strict";
import { fetchWordTiming, describeWordTiming, wordTimingOutcome } from "../js/word-timing.js";
import { fetchStub, reply } from "./helpers.ts";

test("asks the server for the song's word timing with the API key", async () => {
  const calls: [string, string | undefined, unknown][] = [];
  const fetchImpl = fetchStub((url, init) => (calls.push([url, init?.method, init?.headers]), reply({ record_id: 7, fit: "synced", lines: 12, words: 80 })));
  const result = await fetchWordTiming("song/1", " secret ", { fetchImpl });
  assert.deepEqual(result, { record_id: 7, fit: "synced", lines: 12, words: 80 });
  assert.deepEqual(calls, [["/api/v1/songs/song%2F1/lrclib-words", "POST", { "X-API-Key": "secret" }]]);
});

test("no key means no request", async () => {
  const fetchImpl = fetchStub(() => assert.fail("must not ask"));
  await assert.rejects(fetchWordTiming("s", "  ", { fetchImpl }), /API key/);
});

test("a signed-in host asks without a key: the request goes on the session", async () => {
  const headers: unknown[] = [];
  const fetchImpl = fetchStub((_url, init) => (headers.push(init?.headers), reply({ record_id: 7, fit: "synced", lines: 12, words: 80 })));
  await fetchWordTiming("s", "  ", { host: true, fetchImpl });
  assert.equal(headers.length, 1);
  assert.equal(new Headers(headers[0] as HeadersInit | undefined).get("X-API-Key"), null);
});

test("a host session the server refuses says to sign in again or enter the key", async () => {
  await assert.rejects(fetchWordTiming("s", "", { host: true, fetchImpl: fetchStub(() => reply({}, { status: 401 })) }), /^Error: Sign in again as a host, or enter the game's API key\.$/);
});

test("each refusal is put in words", async () => {
  const failing = (status: number, body: unknown = {}) => fetchStub(() => reply(body, { status }));
  await assert.rejects(fetchWordTiming("s", "k", { fetchImpl: failing(401) }), /API key was not accepted/);
  await assert.rejects(fetchWordTiming("s", "k", { fetchImpl: failing(404, { detail: "Song not found" }) }), /LRCLIB has no word timing/);
  await assert.rejects(fetchWordTiming("s", "k", { fetchImpl: failing(503, { detail: "Online lookups are switched off (ENRICH_ONLINE=0)" }) }), /switched off/);
  await assert.rejects(fetchWordTiming("s", "k", { fetchImpl: failing(503) }), /Could not get word timing \(503\)/);
  await assert.rejects(fetchWordTiming("s", "k", { fetchImpl: failing(500, { detail: ["odd"] }) }), /Could not get word timing \(500\)/);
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
  assert.deepEqual(await wordTimingOutcome("s", "k", { fetchImpl: good }), { ok: true, message: "Word timing found: 5 words in 2 lines." });
  const none = fetchStub(() => reply({}, { status: 404 }));
  assert.deepEqual(await wordTimingOutcome("s", "k", { fetchImpl: none }), { ok: false, message: "LRCLIB has no word timing for this song." });
  const broken: typeof fetch = async () => {
    throw "offline";
  };
  assert.deepEqual(await wordTimingOutcome("s", "k", { fetchImpl: broken }), { ok: false, message: "offline" });
});

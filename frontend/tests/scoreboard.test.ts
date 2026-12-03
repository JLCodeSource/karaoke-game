import { test } from "node:test";
import assert from "node:assert/strict";
import { brokenStorage, fetchStub, memoryStorage, reply } from "./helpers.ts";
import { NIGHT_HOURS, nightBoard, nightLeaders, nightStart, type NightEntry } from "../js/scoreboard.js";

const entry = (name: string, total: number, best_combo = 0, perfects = 0): NightEntry => ({ name, total, songs: 1, best_combo, perfects });

test("the night's board is the server's, asked for since the night began", async () => {
  const asked: string[] = [];
  const entries = [entry("Ann", 130, 15, 7)];
  const fetchImpl = fetchStub((url) => {
    asked.push(url);
    return reply({ entries });
  });
  assert.deepEqual(await nightBoard(new Date("2026-12-02T20:00:00Z"), { fetchImpl }), entries);
  assert.deepEqual(asked, ["/api/v1/scoreboard/night?since=2026-12-02T20%3A00%3A00.000Z"]);
});

test("with the server down or refusing, the board is empty rather than an error on the TV", async () => {
  assert.deepEqual(await nightBoard(new Date(0), { fetchImpl: fetchStub(() => reply({}, { status: 503 })) }), []);
  assert.deepEqual(await nightBoard(new Date(0), { fetchImpl: fetchStub(() => Promise.reject(new TypeError("offline"))) }), []);
});

test("the night's leaders: the best combo and the most Perfects, the first to get there on a tie, nobody for none", () => {
  const ann = entry("Ann", 130, 15, 7);
  const bob = entry("Bob", 85, 15, 9);
  const dee = entry("Dee", 140);
  assert.deepEqual(nightLeaders([dee, ann, bob]), { bestCombo: ann, mostPerfects: bob });
  assert.deepEqual(nightLeaders([dee]), { bestCombo: null, mostPerfects: null });
  assert.deepEqual(nightLeaders([]), { bestCombo: null, mostPerfects: null });
});

test("the night starts when the TV first opens, and a reload carries on the same night", () => {
  const storage = memoryStorage();
  const opened = Date.parse("2026-12-02T20:00:00Z");
  assert.equal(nightStart(storage, opened).getTime(), opened);
  assert.equal(nightStart(storage, opened + 3_600_000).getTime(), opened, "a reload an hour later");
});

test("a TV left on into the next day starts a new night, and one without storage starts at the page", () => {
  const opened = Date.parse("2026-12-02T20:00:00Z");
  const storage = memoryStorage();
  nightStart(storage, opened);
  const later = opened + (NIGHT_HOURS + 1) * 3_600_000;
  assert.equal(nightStart(storage, later).getTime(), later);
  assert.equal(nightStart(brokenStorage, later).getTime(), later);
  assert.equal(nightStart(undefined, later).getTime(), later);
});

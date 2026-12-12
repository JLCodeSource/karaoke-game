// Which phone sings which part of a turn (room-client.ts).
import assert from "node:assert/strict";
import { test } from "node:test";
import { singerSeats, type Seat } from "../js/room-client.ts";

const seat = (id: string, name = "", mic = true): Seat => ({ id, name, account: false, mic, video: false, join: "", audio: null, camera: null });
const ids = (seats: (Seat | null)[]): (string | null)[] => seats.map((s) => s?.id ?? null);

test("each named singer gets the phone under their name, whatever the order they joined or how it is capitalised", () => {
  assert.deepEqual(ids(singerSeats([seat("1", "Bob"), seat("2", "ann")], ["Ann", "BOB"])), ["2", "1"]);
});

test("a singer no phone is named for gets the next phone with its mic on that is nobody else's", () => {
  assert.deepEqual(ids(singerSeats([seat("1"), seat("2", "Bob"), seat("3")], ["Ann", "Bob"])), ["1", "2"]);
});

test("a turn open to anyone takes the first two mics, in the order the phones joined", () => {
  assert.deepEqual(ids(singerSeats([seat("1", "", false), seat("2"), seat("3"), seat("4")], [])), ["2", "3"]);
});

test("a phone with its mic off sings nothing, even under the singer's name", () => {
  assert.deepEqual(ids(singerSeats([seat("1", "Ann", false)], ["Ann", "Bob"])), [null, null]);
});

test("only two sing at once", () => {
  assert.deepEqual(ids(singerSeats([seat("1"), seat("2"), seat("3")], ["Ann", "Bob", "Cat"])), ["1", "2"]);
});

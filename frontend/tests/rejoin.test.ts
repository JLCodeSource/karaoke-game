import { test } from "node:test";
import assert from "node:assert/strict";
import { brokenStorage, memoryStorage } from "./helpers.ts";
import { createRejoinStore, REJOIN_TTL_MS } from "../js/rejoin.js";

const seat = { room: "r1", token: "t1", secret: "s1" };

test("a saved seat is read back, by this page and by the next one, until its time is up", () => {
  const storage = memoryStorage();
  let now = 1_000;
  createRejoinStore(storage, () => now).save(seat);
  now += REJOIN_TTL_MS - 1;
  assert.deepEqual(createRejoinStore(storage, () => now).load(), seat);
  now += 1;
  assert.equal(createRejoinStore(storage, () => now).load(), null);
  assert.equal(storage.data.size, 0, "an expired seat is not left behind");
});

test("touching it counts the time from now", () => {
  let now = 1_000;
  const store = createRejoinStore(memoryStorage(), () => now);
  store.save(seat);
  now += REJOIN_TTL_MS - 1;
  store.touch();
  now += REJOIN_TTL_MS - 1;
  assert.deepEqual(store.load(), seat);
});

test("forgetting it leaves nothing, and a touch after that does not bring it back", () => {
  const storage = memoryStorage();
  const store = createRejoinStore(storage);
  store.save(seat);
  store.forget();
  store.touch();
  assert.equal(store.load(), null);
  assert.equal(storage.data.size, 0);
});

test("a storage that is blocked or missing keeps the seat for this page only", () => {
  for (const storage of [brokenStorage, null]) {
    const store = createRejoinStore(storage);
    store.save(seat);
    assert.deepEqual(store.load(), seat);
    store.forget();
    assert.equal(store.load(), null);
  }
});

test("what is stored is not a seat: nothing", () => {
  for (const text of ["nonsense", "{}", '{"room":"r","token":"t","secret":5,"seen":1}', "null"]) {
    assert.equal(createRejoinStore(memoryStorage({ "phone-rejoin": text }), () => 2).load(), null, text);
  }
});

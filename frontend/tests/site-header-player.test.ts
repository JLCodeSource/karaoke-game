// A signed-in player who is not a host is named, with no badge.
import { test } from "node:test";
import assert from "node:assert/strict";
import { openHeader } from "./site-header-fake.ts";

const page = await openHeader(200, { player_id: "p2", name: "Bob", host: false });

test("a signed-in player is named in the header, with no Host badge", () => {
  const who = page.el("site-who");
  assert.equal(who.hidden, false);
  assert.equal(who.textContent, "Signed in as Bob");
  assert.equal(who.children.length, 0);
});

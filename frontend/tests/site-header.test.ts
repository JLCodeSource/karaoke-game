// The shared header shows who is signed in, and marks a host (karaoke-frontend.13, design audit X1).
import { test } from "node:test";
import assert from "node:assert/strict";
import { openHeader } from "./site-header-fake.ts";

const page = await openHeader(200, { player_id: "p1", name: "Ann", host: true });

test("a signed-in host is named in the header, with a Host badge", () => {
  const who = page.el("site-who");
  assert.equal(who.hidden, false);
  assert.match(who.textContent, /^Signed in as Ann/);
  const badge = who.children[0];
  assert.equal(badge?.className, "badge");
  assert.equal(badge?.textContent, "Host");
});

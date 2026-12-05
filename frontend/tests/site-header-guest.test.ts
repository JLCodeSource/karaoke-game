// A guest sees no name: the header's Account link is where they sign in.
import { test } from "node:test";
import assert from "node:assert/strict";
import { openHeader } from "./site-header-fake.ts";

const page = await openHeader(401, { detail: "Not signed in" });

test("a guest's header names nobody", () => {
  assert.equal(page.el("site-who").hidden, true);
  assert.equal(page.el("site-who").textContent, "");
});

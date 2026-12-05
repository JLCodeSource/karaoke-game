// The recordings page for someone not signed in: a way to sign in, and no request for anyone's recordings.
import { test } from "node:test";
import assert from "node:assert/strict";
import { openRecordingsPage } from "./recordings-page-fake.ts";

const { page, sent } = await openRecordingsPage({ signedIn: false });

test("signed out: the page asks them to sign in and never asks for recordings", () => {
  assert.equal(page.el("signed-out").hidden, false);
  assert.equal(page.el("signed-in").hidden, true);
  assert.ok(!sent.some((s) => s.includes("/recordings")), sent.join(","));
});

// The recordings page with nothing recorded yet (karaoke-video-recordings-page).
import { test } from "node:test";
import assert from "node:assert/strict";
import { openRecordingsPage } from "./recordings-page-fake.ts";

const { page, sent } = await openRecordingsPage({ recordings: [] });

test("with nothing recorded the page says so and lists nothing", () => {
  assert.equal(page.el("signed-in").hidden, false);
  assert.equal(page.el("recording-list").children.length, 0);
  assert.ok(sent.includes("GET /api/v1/me/recordings"), "the list was asked for");
  assert.equal(page.el("empty").hidden, false);
});

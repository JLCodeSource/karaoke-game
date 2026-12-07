// watch.html opened without a token, or with a mangled one: nothing is asked of the server (karaoke-video-share-link).
import { test } from "node:test";
import assert from "node:assert/strict";
import { openViewer } from "./watch-page-fake.ts";

const { page, sent } = await openViewer("#not/a token");

test("a link with no usable token asks nothing and says the link is incomplete", () => {
  assert.deepEqual(sent, []);
  assert.match(page.el("message").textContent, /incomplete/);
});

// A share link that was revoked, expired or whose recording was deleted (karaoke-video-share-link).
import { test } from "node:test";
import assert from "node:assert/strict";
import { TOKEN, mediaIn, openViewer } from "./watch-page-fake.ts";

const { page } = await openViewer(`#${TOKEN}`, 404, { detail: "This link does not work any more" });

test("a dead link says so and plays nothing", () => {
  assert.equal(mediaIn(page.el("player")), null);
  assert.match(page.el("message").textContent, /does not work any more/);
});

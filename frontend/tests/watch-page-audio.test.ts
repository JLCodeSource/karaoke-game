// A shared audio take plays as <audio> (karaoke-video-share-link).
import { test } from "node:test";
import assert from "node:assert/strict";
import { TOKEN, mediaIn, openViewer } from "./watch-page-fake.ts";

const { page } = await openViewer(`#${TOKEN}`, 200, { kind: "audio", content_type: "audio/webm", created_at: 1_700_000_000 });

test("an audio take gets an <audio> player", () => {
  assert.equal(mediaIn(page.el("player"))?.tagName, "AUDIO");
});

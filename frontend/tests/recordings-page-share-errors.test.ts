// When the server refuses a share action, the recordings page says why (karaoke-video-share-link).
import { test } from "node:test";
import assert from "node:assert/strict";
import { settle } from "./fake-dom.ts";
import { aRecording } from "./helpers.ts";
import { openRecordingsPage } from "./recordings-page-fake.ts";

const opened = await openRecordingsPage({ recordings: [aRecording({ recording_id: "v1", kind: "video" })] });
const row = opened.page.el("recording-list").children[0];
const click = async (selector: string): Promise<void> => {
  const found = row?.querySelector(selector);
  if (!found) throw new Error(`no ${selector}`);
  await found.fire("click");
  await settle();
};
const message = (): string => opened.page.el("message").textContent;

test("a refused list, link or revoke each shows the reason, and the new link is not shown", async () => {
  opened.shareRefusal = 503;
  await click("button.share");
  assert.equal(message(), "Could not list the links (503)");
  await click("button.make-link");
  assert.equal(message(), "Could not make the link (503)");
  assert.equal(row?.querySelector("input.link")?.hidden, true);
  opened.shareRefusal = null;
  await click("button.make-link");
  assert.equal(row?.querySelector("ul.links")?.children.length, 1);
  opened.shareRefusal = 500;
  await click("button.revoke");
  assert.equal(message(), "Could not revoke the link (500)");
});

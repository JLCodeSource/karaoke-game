// The recordings page's filter: all recordings, audio takes only, or videos only (karaoke-video-recordings-page).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { settle } from "./fake-dom.ts";
import { aRecording } from "./helpers.ts";
import { openRecordingsPage } from "./recordings-page-fake.ts";

const { page, sent } = await openRecordingsPage({
  recordings: [aRecording({ recording_id: "v1", kind: "video" }), aRecording({ recording_id: "a1", kind: "audio" })],
});
const shown = (): (string | undefined)[] => page.el("recording-list").children.map((row) => (row.querySelector("video") ?? row.querySelector("audio"))?.src);
const choose = async (kind: string): Promise<void> => {
  page.el("kind").value = kind;
  await page.el("kind").fire("change");
  await settle();
};

test("recordings.html offers all, audio takes and videos", () => {
  const html = readFileSync(new URL("../recordings.html", import.meta.url), "utf8");
  for (const value of ["", "audio", "video"]) assert.match(html, new RegExp(`<option value="${value}"`), value);
});

test("choosing a kind asks the server for that kind and shows only those", async () => {
  await choose("video");
  assert.equal(sent.at(-1), "GET /api/v1/me/recordings?kind=video");
  assert.deepEqual(shown(), ["/api/v1/recordings/v1"]);
  await choose("audio");
  assert.deepEqual(shown(), ["/api/v1/recordings/a1"]);
  await choose("");
  assert.equal(sent.at(-1), "GET /api/v1/me/recordings");
  assert.equal(shown().length, 2);
});

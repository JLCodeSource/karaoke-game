// The recordings page (recordings.html): a signed-in player lists and plays their own takes and videos
// (karaoke-video-recordings-page). Everything shown comes from the server as text, never as markup.
import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import type { FakeElement } from "./fake-dom.ts";
import { aRecording } from "./helpers.ts";
import { RECORDINGS_IDS, openRecordingsPage } from "./recordings-page-fake.ts";
const HTML = new URL("../recordings.html", import.meta.url);

test("recordings.html has every element the page uses, its own stylesheet and module, and no inline style", () => {
  assert.ok(existsSync(HTML), "recordings.html is missing");
  const html = readFileSync(HTML, "utf8");
  for (const id of RECORDINGS_IDS) assert.match(html, new RegExp(`id="${id}"`), id);
  assert.match(html, /<link rel="stylesheet" href="css\/recordings.css">/);
  assert.ok(existsSync(new URL("../css/recordings.css", import.meta.url)), "css/recordings.css is missing");
  assert.match(html, /<script type="module" src="js\/recordings-page.js"><\/script>/);
  assert.doesNotMatch(html, /<style|\sstyle=/);
});

const { page, sent } = await openRecordingsPage({
  recordings: [
    aRecording({ recording_id: "v1", kind: "video", content_type: "video/webm", song_id: "night-tune", created_at: 1_700_000_100 }),
    aRecording({ recording_id: "a1", kind: "audio", song_id: "<b>bold</b>" }),
  ],
});
const el = (id: string): FakeElement => page.el(id);
const rows = (): FakeElement[] => el("recording-list").children;

test("signed in: the player's name shows and the sign-in prompt does not", () => {
  assert.equal(el("signed-in").hidden, false);
  assert.equal(el("signed-out").hidden, true);
  assert.equal(el("me").textContent, "Ann");
  assert.ok(sent.includes("GET /api/v1/me/recordings"));
});

test("each recording is a row that plays it: a video as <video>, a take as <audio>, from the owner-only URL", () => {
  assert.equal(rows().length, 2);
  const [video, audio] = rows().map((row) => row.querySelector("video") ?? row.querySelector("audio"));
  assert.equal(video?.tagName, "VIDEO");
  assert.equal(video?.src, "/api/v1/recordings/v1");
  assert.equal(audio?.tagName, "AUDIO");
  assert.equal(audio?.src, "/api/v1/recordings/a1");
  for (const media of [video, audio]) {
    assert.equal(media?.attributes["controls"], "");
    assert.equal(media?.attributes["preload"], "metadata", "only the length is fetched until play is pressed");
  }
  assert.equal(el("empty").hidden, true);
});

test("a row says what it is as text: kind, song and date, so a song id with markup in it stays text", () => {
  const [video, audio] = rows();
  assert.match(video?.textContent ?? "", /Video/);
  assert.match(video?.textContent ?? "", /night-tune/);
  assert.match(audio?.textContent ?? "", /Audio take/);
  assert.match(audio?.textContent ?? "", /<b>bold<\/b>/);
  assert.equal(el("recording-list").innerHTML, "", "nothing is written as markup");
  assert.ok(rows().every((row) => row.innerHTML === ""));
});

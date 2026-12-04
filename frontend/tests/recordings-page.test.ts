// The recordings page (recordings.html): a signed-in player lists and plays their own takes and videos
// (karaoke-video-recordings-page). Everything shown comes from the server as text, never as markup.
import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { settle, type FakeElement } from "./fake-dom.ts";
import { aRecording } from "./helpers.ts";
import { RECORDINGS_IDS, mediaOf, openRecordingsPage } from "./recordings-page-fake.ts";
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

const opened = await openRecordingsPage({
  recordings: [
    aRecording({ recording_id: "v1", kind: "video", content_type: "video/webm", song_id: "night-tune", created_at: 1_700_000_100 }),
    aRecording({ recording_id: "a1", kind: "audio", song_id: "<b>bold</b>" }),
  ],
});
const { page, sent } = opened;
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
  const [video, audio] = rows().map(mediaOf);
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

const deletes = (): string[] => sent.filter((s) => s.startsWith("DELETE"));
const button = (row: FakeElement | undefined, cls: string): FakeElement => {
  const found = row?.querySelector(`button.${cls}`);
  if (!found) throw new Error(`no button.${cls} in the row`);
  return found;
};

test("delete asks first: Keep sends nothing and puts the row back as it was", async () => {
  const [video] = rows();
  assert.equal(button(video, "confirm-delete").hidden, true, "no confirm until Delete is pressed");
  await button(video, "delete").fire("click");
  assert.equal(button(video, "delete").hidden, true);
  assert.equal(button(video, "confirm-delete").hidden, false);
  assert.match(button(video, "confirm-delete").textContent, /for good/);
  await button(video, "keep").fire("click");
  assert.equal(button(video, "delete").hidden, false);
  assert.equal(button(video, "confirm-delete").hidden, true);
  assert.deepEqual(deletes(), []);
});

test("when the server refuses, the row stays and the page says why", async () => {
  opened.deleteStatus = 500;
  const [video] = rows();
  await button(video, "delete").fire("click");
  await button(video, "confirm-delete").fire("click");
  await settle();
  assert.deepEqual(deletes(), ["DELETE /api/v1/recordings/v1"]);
  assert.equal(rows().length, 2);
  assert.match(el("message").textContent, /Could not delete the recording \(500\)/);
  opened.deleteStatus = 204;
});

test("confirming deletes it on the server and takes the row away; the last one leaves the empty note", async () => {
  for (const id of ["v1", "a1"]) {
    const target = rows()[0];
    await button(target, "delete").fire("click");
    await button(target, "confirm-delete").fire("click");
    await settle();
    assert.ok(deletes().includes(`DELETE /api/v1/recordings/${id}`), id);
    assert.equal(el("message").textContent, "Deleted.");
  }
  assert.equal(rows().length, 0);
  assert.equal(el("empty").hidden, false);
  assert.deepEqual(opened.recordings, []);
});

test("a signed-in player reaches the page from the account page", () => {
  const account = readFileSync(new URL("../account.html", import.meta.url), "utf8");
  const signedIn = account.slice(account.indexOf('id="signed-in"'), account.indexOf('id="form"'));
  assert.match(signedIn, /<a href="recordings.html">Your recordings<\/a>/);
});

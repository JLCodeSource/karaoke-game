// karaoke-recordings-row-title: a take is named by its song's title and artist, not by the song's id.
import { test } from "node:test";
import assert from "node:assert/strict";
import { aRecording } from "./helpers.ts";
import { openRecordingsPage } from "./recordings-page-fake.ts";

const opened = await openRecordingsPage({
  recordings: [
    aRecording({ recording_id: "v1", kind: "video", content_type: "video/webm", song_id: "id-one" }),
    aRecording({ recording_id: "a1", song_id: "id-one" }),
    aRecording({ recording_id: "a2", song_id: "id-two" }),
    aRecording({ recording_id: "a3", song_id: "id-gone" }),
  ],
  songs: { "id-one": { title: "Paper Moons", artist: "The Invented" }, "id-two": { title: "Tin Roof" } },
});
const rows = () => opened.page.el("recording-list").children;
const named = (row: number): string => rows()[row]?.querySelector("p.what")?.textContent.split(" · ")[0] ?? "";

test("a row names its song by title and artist, and its buttons are spoken the same way", () => {
  assert.equal(named(0), "Video of Paper Moons - The Invented");
  assert.equal(named(1), "Audio take of Paper Moons - The Invented");
  assert.equal(named(2), "Audio take of Tin Roof");
  const button = rows()[0]?.querySelector("button.delete");
  assert.equal(button?.attributes["aria-label"], "Delete the Video of Paper Moons - The Invented");
});

test("a song that no longer exists is named by its id", () => {
  assert.equal(named(3), "Audio take of id-gone");
});

test("each song is asked about once, however many takes it has", () => {
  assert.deepEqual(opened.sent.filter((s) => s.startsWith("GET /songs/")).sort(), ["GET /songs/id-gone", "GET /songs/id-one", "GET /songs/id-two"]);
});

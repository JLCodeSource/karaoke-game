import { test } from "node:test";
import assert from "node:assert/strict";
import { blindCandidates, clampExcerpt, oneOptionNote, describeExcerpt, loopExcerpt, ratingBody, songLength, saveRating, stemUrl, type LabSong } from "../js/lab.js";
import { FakeMedia, fetchStub, reply } from "./helpers.ts";

const song: LabSong = { id: "song/1", artist: "Invented Band", title: "A Very Long Invented Title (Live)" };

test("options go under letters, in the order the random numbers pick", () => {
  assert.deepEqual(
    blindCandidates(["fast", "high", "melband"], () => 0),
    [
      { label: "A", option: "high" },
      { label: "B", option: "melband" },
      { label: "C", option: "fast" },
    ],
  );
  const options = ["fast", "high", "melband", "supplied"];
  const shown = blindCandidates(options);
  assert.deepEqual(shown.map((c) => c.label), ["A", "B", "C", "D"]);
  assert.deepEqual(shown.map((c) => c.option).sort(), [...options].sort());
});

test("an excerpt stays inside the song", () => {
  assert.deepEqual(clampExcerpt(30, 20, 200), { start: 30, duration: 20 });
  assert.deepEqual(clampExcerpt(-5, 20, 200), { start: 0, duration: 20 });
  assert.deepEqual(clampExcerpt(190, 20, 200), { start: 190, duration: 10 });
  assert.deepEqual(clampExcerpt(250, 20, 200), { start: 180, duration: 20 }); // starts too late: moved back so it fits
  assert.deepEqual(clampExcerpt(10, 20, null), { start: 10, duration: 20 }); // length unknown
  assert.deepEqual(clampExcerpt(10, 0, null), { start: 10, duration: 1 }); // never empty
  assert.deepEqual(clampExcerpt(10, Number.NaN, null), { start: 10, duration: 60 }); // not a number: a default
  assert.deepEqual(clampExcerpt(Number.NaN, 20, null), { start: 45, duration: 20 }); // no start: the default one
});


test("a stem's audio is the data route with ?option=", () => {
  assert.equal(stemUrl("song/1", "melband", "backing"), "/data/accompaniment/song%2F1?option=melband");
  assert.equal(stemUrl("song/1", "melband", "vocals"), "/data/vocals/song%2F1?option=melband");
});

test("the page names the artist, the full title, the start and the duration", () => {
  assert.equal(describeExcerpt(song, { start: 65, duration: 30 }), "Invented Band - A Very Long Invented Title (Live) · from 1:05 · 30 s");
});

test("a rating carries the song as it was heard, the excerpt, the option and the stem", () => {
  assert.deepEqual(ratingBody(song, { start: 65, duration: 30 }, "melband", "vocals", 4), {
    song_id: "song/1",
    artist: "Invented Band",
    title: "A Very Long Invented Title (Live)",
    excerpt_start: 65,
    excerpt_duration: 30,
    option: "melband",
    stem: "vocals",
    score: 4,
  });
});

test("a rating is posted as JSON and the store's answer says whether it was kept", async () => {
  const calls: { url: string; init?: RequestInit }[] = [];
  const body = ratingBody(song, { start: 0, duration: 10 }, "high", "backing", 5);
  const kept = await saveRating(body, fetchStub((url, init) => (calls.push({ url, init }), reply({ rating_id: "r1" }, { status: 201 }))));
  assert.deepEqual(kept, { ok: true });
  assert.equal(calls[0]?.url, "/api/v1/ratings");
  assert.equal(calls[0]?.init?.method, "POST");
  assert.equal(calls[0]?.init?.body, JSON.stringify(body));
  assert.deepEqual((calls[0]?.init?.headers as Record<string, string>)["Content-Type"], "application/json");
});

test("a rating that is refused says why, and a dead network says so", async () => {
  const body = ratingBody(song, { start: 0, duration: 10 }, "high", "backing", 5);
  assert.deepEqual(await saveRating(body, fetchStub(() => reply({ detail: "Sign in to rate" }, { status: 401 }))), { ok: false, message: "Sign in to rate" });
  assert.deepEqual(await saveRating(body, fetchStub(() => reply({}, { status: 500 }))), { ok: false, message: "The rating was not saved (500)" });
  const offline: typeof fetch = async () => {
    throw new Error("offline");
  };
  assert.deepEqual(await saveRating(body, offline), { ok: false, message: "The rating was not saved: offline" });
});

test("playback that reaches the end of the excerpt goes back to its start, until stopped", () => {
  const media = new FakeMedia();
  const stop = loopExcerpt(media.element, { start: 10, duration: 5 });
  media.currentTime = 12;
  media.emit("timeupdate");
  assert.equal(media.currentTime, 12);
  media.currentTime = 15.1;
  media.emit("timeupdate");
  assert.equal(media.currentTime, 10);
  stop();
  media.currentTime = 99;
  media.emit("timeupdate");
  assert.equal(media.currentTime, 99);
});

test("characterisation: a song's length is the audio duration only when it is a real, finite length", () => {
  const media = new FakeMedia();
  assert.equal(songLength(media.element), null); // metadata not loaded: NaN
  media.duration = Number.POSITIVE_INFINITY;
  assert.equal(songLength(media.element), null); // a stream with no end
  media.duration = 0;
  assert.equal(songLength(media.element), null);
  media.duration = 187.4;
  assert.equal(songLength(media.element), 187.4);
});

test("characterisation: an excerpt as long as the song, or longer than it, stays inside it", () => {
  assert.deepEqual(clampExcerpt(0, 30, 30), { start: 0, duration: 30 });
  assert.deepEqual(clampExcerpt(0, 30, 20), { start: 0, duration: 20 });
  assert.deepEqual(clampExcerpt(5, 30, 20), { start: 5, duration: 15 }); // starts inside, too long: cut at the end
  assert.deepEqual(clampExcerpt(20, 10, 20), { start: 10, duration: 10 }); // starts at the very end
});

// design audit L1: "needs at least two options" said nothing of how a song gets a second one
test("a song with one option says which it has, and that songs imported from Your music have several", () => {
  assert.equal(
    oneOptionNote(["high"], { high: "complete" }),
    "This song has one separation, High, so there is nothing to compare. Songs imported from Your music are separated several ways: choose one of those.",
  );
  assert.equal(oneOptionNote(["supplied"], null), "This song has one separation, Supplied with the song, so there is nothing to compare. Songs imported from Your music are separated several ways: choose one of those.");
});

test("a song whose other options are still being made says so: come back when they are done", () => {
  assert.equal(
    oneOptionNote(["fast"], { fast: "complete", melband: "processing", high: "pending" }),
    "Only Fast is ready so far. Melband and High are still being separated: come back when they are done.",
  );
  assert.equal(oneOptionNote(["fast"], { fast: "complete", high: "pending", bsr368: "error" }), "Only Fast is ready so far. High is still being separated: come back when it is done.");
});

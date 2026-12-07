import { test } from "node:test";
import assert from "node:assert/strict";
import { FakeOption, installPage, setGlobal, settle } from "./fake-dom.ts";
import { reply } from "./helpers.ts";

const page = installPage(["song", "start", "duration", "stem", "score", "save", "status", "excerpt", "choices", "rate", "audio", "song-links", "sing-link", "notes-link"], {
  song: "select",
  start: "input",
  duration: "input",
  stem: "select",
  score: "select",
  save: "button",
  audio: "audio",
});
setGlobal("Option", FakeOption);
Math.random = () => 0; // options come out in a known order

const songs = [
  { song_id: "s1", title: "A Very Long Invented Title (Live)", artist: "Invented Band", status: "completed" },
  { song_id: "s2", title: "Still Cooking", artist: "Nobody", status: "processing" },
  { song_id: "s3", title: "No Artist Here", artist: null, status: "completed" },
];
const calls: { url: string; init?: RequestInit }[] = [];
let ratingStatus = 201;
let s3Options = ["high"];
setGlobal("fetch", async (url: string, init?: RequestInit) => {
  calls.push({ url, init });
  if (url.startsWith("/api/v1/songs?")) return reply(songs);
  if (url.endsWith("/stems")) return reply({ active: "high", options: url.includes("/s3/") ? s3Options : ["fast", "high", "melband"] });
  if (url === "/songs/s3/status") return reply({ song_id: "s3", status: "completed", options: { high: "complete", melband: "processing" } });
  if (url === "/api/v1/ratings") return ratingStatus === 201 ? reply({ rating_id: "r" }, { status: 201 }) : reply({ detail: "Sign in to rate" }, { status: ratingStatus });
  throw new Error(`unexpected ${url}`);
});

await import("../js/lab-page.js");
await settle(3);

const audio = page.el("audio");
const buttons = () => page.el("choices").children;
const pick = async (id: string) => {
  page.el("song").value = id;
  await page.el("song").fire("change");
  await settle(3);
};

test("the library's ready songs can be picked", () => {
  assert.equal(calls[0]?.url, "/api/v1/songs?sort=title");
  assert.deepEqual(
    page.el("song").children.map((o) => o.textContent),
    ["Choose a song", "A Very Long Invented Title (Live) - Invented Band", "No Artist Here"],
  );
});

test("the excerpt starts as 60 s from 0:45, which the user can change", async () => {
  assert.equal(page.el("start").value, "45");
  assert.equal(page.el("duration").value, "60");
  await pick("s1");
  assert.equal(page.el("excerpt").textContent, "Invented Band - A Very Long Invented Title (Live) · from 0:45 · 60 s");
});

test("a song with one option has nothing to compare yet, and says what is still being made", async () => {
  await pick("s3");
  assert.equal(buttons().length, 0);
  assert.equal(page.el("status").textContent, "Only High is ready so far. Melband is still being separated: come back when it is done.");
});

test("a song's options appear as blind letters, with the excerpt shown in full", async () => {
  page.el("start").value = "65";
  page.el("duration").value = "30";
  await pick("s1");
  assert.deepEqual(
    buttons().map((b) => b.textContent),
    ["A", "B", "C"],
  );
  assert.equal(page.el("excerpt").textContent, "Invented Band - A Very Long Invented Title (Live) · from 1:05 · 30 s");
  assert.equal(page.el("rate").hidden, true);
});

test("playing a letter starts its stem at the excerpt's start; switching carries on from the same position", async () => {
  page.el("stem").value = "backing";
  await buttons()[0]?.fire("click"); // Math.random() = 0: A is "high"
  assert.equal(audio.src, "/data/accompaniment/s1?option=high");
  await audio.fire("loadedmetadata");
  assert.equal(audio.currentTime, 65);
  assert.equal(audio.played, 1);
  assert.equal(page.el("rate").hidden, false);

  audio.currentTime = 80;
  await buttons()[1]?.fire("click");
  assert.equal(audio.src, "/data/accompaniment/s1?option=melband");
  audio.currentTime = 0; // a new source starts at 0 until it knows its length
  await audio.fire("loadedmetadata");
  assert.equal(audio.currentTime, 80);
});

test("playback loops inside the excerpt", async () => {
  audio.currentTime = 95.5;
  await audio.fire("timeupdate");
  assert.equal(audio.currentTime, 65);
});

test("a rating is saved for the letter that is playing, and only then its option is revealed", async () => {
  page.el("score").value = "4";
  await page.el("save").fire("click");
  await settle(3);
  const post = calls.at(-1);
  assert.equal(post?.url, "/api/v1/ratings");
  assert.deepEqual(JSON.parse(String(post?.init?.body)), {
    song_id: "s1",
    artist: "Invented Band",
    title: "A Very Long Invented Title (Live)",
    excerpt_start: 65,
    excerpt_duration: 30,
    option: "melband",
    stem: "backing",
    score: 4,
  });
  assert.equal(page.el("status").textContent, "Saved");
  assert.deepEqual(
    buttons().map((b) => b.textContent),
    ["A", "B · Melband", "C"],
  );
});

test("a refused rating shows why and keeps the option hidden", async () => {
  ratingStatus = 401;
  await buttons()[2]?.fire("click");
  await audio.fire("loadedmetadata");
  await page.el("save").fire("click");
  await settle(3);
  assert.equal(page.el("status").textContent, "Sign in to rate");
  assert.equal(buttons()[2]?.textContent, "C");
});

test("changing the excerpt starts the listening over", async () => {
  page.el("start").value = "10";
  await page.el("start").fire("change");
  assert.equal(audio.paused, true);
  assert.equal(page.el("rate").hidden, true);
  await buttons()[0]?.fire("click");
  await audio.fire("loadedmetadata");
  assert.equal(audio.currentTime, 10);
});

test("rating before anything has played asks for a listen first", async () => {
  await page.el("stem").fire("change");
  await page.el("save").fire("click");
  assert.equal(page.el("status").textContent, "Play one of the letters first");
});

test("a song without an artist is rated as Unknown artist (the store needs one)", async () => {
  ratingStatus = 201;
  s3Options = ["fast", "high"];
  await pick("s3");
  await buttons()[0]?.fire("click");
  await audio.fire("loadedmetadata");
  await page.el("save").fire("click");
  await settle(3);
  assert.equal(JSON.parse(String(calls.at(-1)?.init?.body)).artist, "Unknown artist");
});

test("an excerpt running past the end of the song is cut to the audio's real duration", async () => {
  ratingStatus = 201;
  page.el("start").value = "95";
  page.el("duration").value = "30";
  await pick("s1");
  await buttons()[0]?.fire("click");
  audio.duration = 100; // the file's own length, whatever the catalog says
  await audio.fire("loadedmetadata");
  assert.equal(audio.currentTime, 95);
  assert.equal(page.el("excerpt").textContent, "Invented Band - A Very Long Invented Title (Live) · from 1:35 · 5 s");
  audio.currentTime = 100;
  await audio.fire("timeupdate");
  assert.equal(audio.currentTime, 95); // loops at the song's end, not 125 s
  await page.el("save").fire("click");
  await settle(3);
  const body = JSON.parse(String(calls.at(-1)?.init?.body));
  assert.equal(body.excerpt_start, 95);
  assert.equal(body.excerpt_duration, 5);
});

test("a song shorter than the excerpt plays whole, from its start", async () => {
  page.el("start").value = "65";
  page.el("duration").value = "30";
  await pick("s1");
  await buttons()[0]?.fire("click");
  audio.duration = 20;
  await audio.fire("loadedmetadata");
  assert.equal(audio.currentTime, 0);
  assert.equal(page.el("excerpt").textContent, "Invented Band - A Very Long Invented Title (Live) · from 0:00 · 20 s");
  audio.currentTime = 20;
  await audio.fire("timeupdate");
  assert.equal(audio.currentTime, 0);
});

test("choosing another song forgets the previous song's length", async () => {
  // the audio still holds the 20 s song above; the new song's length is not known yet
  page.el("start").value = "65";
  page.el("duration").value = "30";
  await pick("s3");
  assert.equal(page.el("excerpt").textContent, "Unknown artist - No Artist Here · from 1:05 · 30 s");
});

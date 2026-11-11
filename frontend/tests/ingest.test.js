import { test } from "node:test";
import assert from "node:assert/strict";
import { buildManifest, buildForm, uploadSong, pollStatus, describeStages, errorMessage, hasAllowedExtension, listSongs } from "../js/ingest.js";

const file = (name, content = "x") => new File([content], name);

test("buildManifest trims, drops empty optional fields and requires a title", () => {
  assert.deepEqual(buildManifest({ title: "  Tune ", artist: "", language: "en", quality: "fast" }), { title: "Tune", language: "en", quality: "fast" });
  assert.throws(() => buildManifest({ title: "  " }), /title/);
  assert.equal(buildManifest({ title: "t", quality: "bogus" }).quality, undefined);
});

test("hasAllowedExtension is case-insensitive", () => {
  assert.equal(hasAllowedExtension("A.MP3"), true);
  assert.equal(hasAllowedExtension("a.txt"), false);
  assert.equal(hasAllowedExtension("noext"), false);
});

test("buildForm makes the multipart package", async () => {
  const form = buildForm({ manifest: { title: "t" }, audio: file("a.wav"), lyrics: file("lyrics.json", "[]") });
  assert.equal(await form.get("manifest").text(), '{"title":"t"}');
  assert.equal(form.get("manifest").name, "manifest.json");
  assert.equal(form.get("audio").name, "a.wav");
  assert.ok(form.has("lyrics"));
  assert.equal(buildForm({ manifest: { title: "t" }, audio: file("a.mp3") }).has("lyrics"), false);
});

test("buildForm rejects missing or unsupported audio", () => {
  assert.throws(() => buildForm({ manifest: { title: "t" } }), /audio file/);
  assert.throws(() => buildForm({ manifest: { title: "t" }, audio: file("a.txt") }), /must be one of/);
});

class FakeXHR {
  static next = { status: 201, body: { song_id: "id-1" } };
  constructor() { this.upload = {}; this.headers = {}; }
  open(method, url) { this.method = method; this.url = url; }
  setRequestHeader(k, v) { this.headers[k] = v; }
  send() {
    this.upload.onprogress({ lengthComputable: true, loaded: 1, total: 4 });
    this.upload.onprogress({ lengthComputable: true, loaded: 4, total: 4 });
    this.status = FakeXHR.next.status;
    this.responseText = typeof FakeXHR.next.body === "string" ? FakeXHR.next.body : JSON.stringify(FakeXHR.next.body);
    this.onload();
  }
}

test("uploadSong sends the key, reports progress and resolves the body", async () => {
  const seen = [];
  const body = await uploadSong(new FormData(), { apiKey: "k", onProgress: (f) => seen.push(f), XHR: FakeXHR });
  assert.deepEqual(body, { song_id: "id-1" });
  assert.deepEqual(seen, [0.25, 1]);
});

test("uploadSong turns failures into readable messages", async () => {
  FakeXHR.next = { status: 401, body: { detail: "Missing or invalid API key" } };
  await assert.rejects(uploadSong(new FormData(), { XHR: FakeXHR }), /API key was rejected/);
  FakeXHR.next = { status: 422, body: { detail: [{ loc: ["title"], msg: "too short" }] } };
  await assert.rejects(uploadSong(new FormData(), { XHR: FakeXHR }), /title: too short/);
  FakeXHR.next = { status: 500, body: "oops" };
  await assert.rejects(uploadSong(new FormData(), { XHR: FakeXHR }), /500/);
  assert.match(errorMessage(413, null), /too large/);
});

test("pollStatus stops on completed and reports every update", async () => {
  const replies = [{ status: "queued" }, { status: "processing" }, { status: "completed" }];
  const seen = [];
  const final = await pollStatus("id", {
    fetchImpl: async () => ({ ok: true, json: async () => replies.shift() }),
    onUpdate: (s) => seen.push(s.status),
    sleep: async () => {},
  });
  assert.equal(final.status, "completed");
  assert.deepEqual(seen, ["queued", "processing", "completed"]);
});

test("pollStatus returns failed, throws on HTTP errors and gives up", async () => {
  const failed = await pollStatus("id", { fetchImpl: async () => ({ ok: true, json: async () => ({ status: "failed" }) }), sleep: async () => {} });
  assert.equal(failed.status, "failed");
  await assert.rejects(pollStatus("id", { fetchImpl: async () => ({ ok: false, status: 404 }), sleep: async () => {} }), /404/);
  await assert.rejects(pollStatus("id", { maxPolls: 2, fetchImpl: async () => ({ ok: true, json: async () => ({ status: "processing" }) }), sleep: async () => {} }), /Gave up/);
});

test("describeStages labels every stage in order", () => {
  const stages = describeStages({ stages: { upload: "complete", separation: "processing", melody: "pending", lyrics: "none" } });
  assert.deepEqual(stages.map((s) => s.mark), ["done", "working", "waiting", "not supplied"]);
  assert.equal(stages[1].label, "Separating vocals");
});

test("listSongs reads the song list", async () => {
  const songs = await listSongs({ fetchImpl: async (url) => ({ ok: url.endsWith("/api/v1/songs"), json: async () => [{ song_id: "a" }] }) });
  assert.equal(songs[0].song_id, "a");
});

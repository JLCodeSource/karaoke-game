import { test } from "node:test";
import assert from "node:assert/strict";
import { fetchStub, reply, must } from "./helpers.ts";
import { buildManifest, buildForm, uploadSong, pollStatus, describeStages, explainStatus, jobProgress, stepLine, errorMessage, hasAllowedExtension, listSongs, listAllSongs } from "../js/ingest.js";

const file = (name: string, content = "x"): File => new File([content], name);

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
  assert.equal(await (must(form.get("manifest")) as File).text(), '{"title":"t"}');
  assert.equal((must(form.get("manifest")) as File).name, "manifest.json");
  assert.equal((must(form.get("audio")) as File).name, "a.wav");
  assert.ok(form.has("lyrics"));
  assert.equal(buildForm({ manifest: { title: "t" }, audio: file("a.mp3") }).has("lyrics"), false);
});

test("buildForm rejects missing or unsupported audio", () => {
  assert.throws(() => buildForm({ manifest: { title: "t" }, audio: null }), /audio file/);
  assert.throws(() => buildForm({ manifest: { title: "t" }, audio: file("a.txt") }), /must be one of/);
});

class FakeXHR {
  static next: { status: number; body: unknown } = { status: 201, body: { song_id: "id-1" } };
  static last: FakeXHR | null = null;
  upload: { onprogress?: (event: { lengthComputable: boolean; loaded: number; total: number }) => void } = {};
  headers: Record<string, string> = {};
  method = "";
  url = "";
  status = 0;
  responseText = "";
  onload: () => void = () => {};
  open(method: string, url: string): void {
    this.method = method;
    this.url = url;
  }
  setRequestHeader(k: string, v: string): void {
    this.headers[k] = v;
  }
  send(): void {
    FakeXHR.last = this;
    this.upload.onprogress?.({ lengthComputable: true, loaded: 1, total: 4 });
    this.upload.onprogress?.({ lengthComputable: true, loaded: 4, total: 4 });
    this.status = FakeXHR.next.status;
    this.responseText = typeof FakeXHR.next.body === "string" ? FakeXHR.next.body : JSON.stringify(FakeXHR.next.body);
    this.onload();
  }
}
const XHR = FakeXHR as unknown as typeof XMLHttpRequest;

test("uploadSong sends the key, reports progress and resolves the body", async () => {
  const seen: number[] = [];
  const body = await uploadSong(new FormData(), { apiKey: "k", onProgress: (f) => void seen.push(f), XHR });
  assert.deepEqual(body, { song_id: "id-1" });
  assert.deepEqual(seen, [0.25, 1]);
});

test("uploadSong without a key sends no key header, so a signed-in host's session carries the upload", async () => {
  FakeXHR.next = { status: 201, body: { song_id: "id-1" } };
  for (const apiKey of [undefined, "", "  "]) {
    await uploadSong(new FormData(), { apiKey, XHR });
    assert.deepEqual(FakeXHR.last?.headers, {});
  }
});

/** The server answers the next upload with this status and body; the upload must fail with a matching message. */
async function uploadFails(status: number, body: unknown, message: RegExp): Promise<void> {
  FakeXHR.next = { status, body };
  await assert.rejects(uploadSong(new FormData(), { XHR }), message);
}

test("uploadSong turns failures into readable messages", async () => {
  await uploadFails(401, { detail: "Missing or invalid API key" }, /API key was rejected/);
  await uploadFails(422, { detail: [{ loc: ["title"], msg: "too short" }] }, /title: too short/);
  await uploadFails(500, "oops", /500/);
  assert.match(errorMessage(413, null), /too large/);
});

test("pollStatus stops on completed and reports every update", async () => {
  const replies = [{ status: "queued" }, { status: "processing" }, { status: "completed" }];
  const seen: string[] = [];
  const final = await pollStatus("id", {
    fetchImpl: fetchStub(() => reply(replies.shift())),
    onUpdate: (s) => void seen.push(s.status),
    sleep: async () => {},
  });
  assert.equal(final.status, "completed");
  assert.deepEqual(seen, ["queued", "processing", "completed"]);
});

test("pollStatus returns failed, throws on HTTP errors and gives up", async () => {
  const failed = await pollStatus("id", { fetchImpl: fetchStub(() => reply({ status: "failed" })), sleep: async () => {} });
  assert.equal(failed.status, "failed");
  await assert.rejects(pollStatus("id", { fetchImpl: fetchStub(() => reply({}, { status: 404 })), sleep: async () => {} }), /404/);
  await assert.rejects(pollStatus("id", { maxPolls: 2, fetchImpl: fetchStub(() => reply({ status: "processing" })), sleep: async () => {} }), /Gave up/);
});

// design audit P2: a "failed" or "being prepared" tag said nothing of why, how far along, or what to do
test("a failed song says at which step and why, in plain words", () => {
  assert.equal(
    explainStatus({ status: "failed", stages: { upload: "complete", separation: "error", melody: "pending", lyrics: "none" }, error: "out of GPU memory" }),
    "It failed while separating vocals: out of GPU memory.",
  );
  assert.equal(explainStatus({ status: "failed", stages: { upload: "complete" }, error: null }), "It failed, and the server gave no reason.");
});

test("a song being prepared lists its steps and what each is doing; lyrics nobody supplied are left out", () => {
  assert.equal(
    explainStatus({ status: "processing", stages: { upload: "complete", separation: "processing", melody: "pending", lyrics: "none" } }),
    "Uploaded: done. Separating vocals: working. Finding the notes: waiting. It can be sung once every step is done.",
  );
});

test("describeStages labels every stage in order", () => {
  const stages = describeStages({ status: "processing", stages: { upload: "complete", separation: "processing", melody: "pending", lyrics: "none" } });
  assert.deepEqual(stages.map((s) => s.mark), ["done", "working", "waiting", "not supplied"]);
  assert.equal(stages[1]?.label, "Separating vocals");
});

test("listSongs reads the song list", async () => {
  const songs = await listSongs({ fetchImpl: fetchStub((url) => reply(url.endsWith("/api/v1/songs") ? [{ song_id: "a" }] : [], { status: url.endsWith("/api/v1/songs") ? 200 : 500 })) });
  assert.equal(songs[0]?.song_id, "a");
});

const songRows = (total: number) => Array.from({ length: total }, (_, i) => ({ song_id: `s${i + 1}` }));
/** A catalog that pages by limit and offset and says its size in X-Total-Count. */
function catalog(total: number, size = 2) {
  const urls: string[] = [];
  const fetchImpl = fetchStub((url) => {
    urls.push(url);
    const query = new URL(url, "http://x").searchParams;
    const offset = Number(query.get("offset") ?? "0");
    return reply(songRows(total).slice(offset, offset + Number(query.get("limit"))), { headers: { "X-Total-Count": String(total) } });
  });
  return { urls, fetchImpl };
}

test("listAllSongs reads every page of the catalog, keeping the search and sort", async () => {
  const { urls, fetchImpl } = catalog(5, 200);
  const all = await listAllSongs({ fetchImpl, params: new URLSearchParams({ q: "la", sort: "title" }) });
  assert.equal(all.length, 5);
  assert.deepEqual(urls, ["/api/v1/songs?q=la&sort=title&limit=200&offset=0"]);
});

test("listAllSongs asks for the next page by offset while songs remain", async () => {
  const fetchImpl = fetchStub((url) => {
    const offset = Number(new URL(url, "http://x").searchParams.get("offset"));
    return reply(songRows(450).slice(offset, offset + 200), { headers: { "X-Total-Count": "450" } });
  });
  const all = await listAllSongs({ fetchImpl });
  assert.equal(all.length, 450);
  assert.equal(all[449]?.song_id, "s450");
});

test("listAllSongs on an empty catalog takes one request", async () => {
  const { urls, fetchImpl } = catalog(0);
  assert.deepEqual(await listAllSongs({ fetchImpl }), []);
  assert.equal(urls.length, 1);
});

test("listAllSongs stops at the page cap", async () => {
  const fetchImpl = fetchStub(() => reply(songRows(200), { headers: { "X-Total-Count": "999999" } }));
  assert.equal((await listAllSongs({ fetchImpl })).length, 200 * 50);
});

test("listAllSongs without X-Total-Count (no catalog) takes the one answer", async () => {
  let calls = 0;
  const fetchImpl = fetchStub(() => (calls++, reply(songRows(3))));
  assert.equal((await listAllSongs({ fetchImpl })).length, 3);
  assert.equal(calls, 1);
});

test("listAllSongs says so when the server refuses", async () => {
  await assert.rejects(listAllSongs({ fetchImpl: fetchStub(() => reply([], { status: 500 })) }), /Could not list songs \(500\)/);
});

// design audit I2: the bar measured only the upload, so it read as finished while the song was minutes from ready
test("the bar measures the whole job: the upload is its first twentieth, then the server's progress", () => {
  assert.equal(jobProgress(null, 0.5), 0.025);
  assert.equal(jobProgress(null, 1), 0.05);
  assert.equal(jobProgress({ status: "processing", progress: 50 }, 1), 0.5);
  assert.equal(jobProgress({ status: "completed", progress: 100 }, 1), 1);
  assert.equal(jobProgress({ status: "processing" }, 1), 0.05, "no progress from the server: the upload is done");
});

test("a running step says how long so far, and the separation how long it usually takes at that quality", () => {
  const [, separation, melody] = describeStages({ status: "processing", stages: { upload: "complete", separation: "processing", melody: "processing" } });
  assert.ok(separation && melody);
  assert.equal(stepLine(separation, 65, "fast"), "Separating vocals: working, 1:05 so far (usually about 8 s per minute of song)");
  assert.equal(stepLine(separation, 3, "high"), "Separating vocals: working, 0:03 so far (usually about 27 s per minute of song)");
  assert.equal(stepLine(melody, 12, "high"), "Finding the notes: working, 0:12 so far");
  assert.equal(stepLine(separation, null, "high"), "Separating vocals: working (usually about 27 s per minute of song)");
  const [upload] = describeStages({ status: "processing", stages: { upload: "complete" } });
  assert.equal(upload && stepLine(upload, 9, "high"), "Uploaded: done", "a finished step says only that");
});

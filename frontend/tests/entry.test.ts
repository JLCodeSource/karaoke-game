import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { installPage, setGlobal, settle } from "./fake-dom.ts";
import { ENTRY_IDS } from "./fake-entry.ts";
import { fetchStub, reply } from "./helpers.ts";

const page = installPage(
  ENTRY_IDS,
);
page.el("next-step").hidden = true; // as in add.html
page.el("host-note").hidden = true;
let statuses: unknown[] = [];
let uploadResult: { status: number; text: string } | "error" = { status: 200, text: JSON.stringify({ song_id: "s 1" }) };
const sent: { url: string; headers: string[] }[] = [];
const seen: { bar: number; label: string; stages: string[] }[] = []; // the page as each status check found it
let clock = 0;
Date.now = () => clock;

class FakeXhr {
  upload: { onprogress: ((e: { lengthComputable: boolean; loaded: number; total: number }) => void) | null } = { onprogress: null };
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  status = 0;
  responseText = "";
  private url = "";
  private headers: string[] = [];
  open(_method: string, url: string): void {
    this.url = url;
  }
  setRequestHeader(name: string): void {
    this.headers.push(name);
  }
  send(): void {
    sent.push({ url: this.url, headers: this.headers });
    queueMicrotask(() => {
      this.upload.onprogress?.({ lengthComputable: true, loaded: 1, total: 4 });
      if (uploadResult === "error") return this.onerror?.();
      this.status = uploadResult.status;
      this.responseText = uploadResult.text;
      this.onload?.();
    });
  }
}
setGlobal("XMLHttpRequest", FakeXhr);
setGlobal(
  "fetch",
  fetchStub(() => {
    seen.push({ bar: Number(page.el("upload-bar").value), label: page.el("upload-label").textContent, stages: page.el("stages").children.map((li) => li.textContent) });
    clock += 65_000; // each check comes 65 s after the one before
    const next = statuses.shift();
    return reply(next);
  }),
);

// the poll waits 2 s between checks: make waits instant
setGlobal("setTimeout", (fn: () => void) => setImmediate(fn));

await import("../js/entry.js");

function fill(audioName = "song.mp3"): void {
  page.el("title").value = "Invented Song";
  page.el("artist").value = "Nobody";
  page.el("quality").value = "fast";
  page.el("audio").files = [new File(["x"], audioName)];
  page.el("lyrics").files = [];
}
test("without a host session the page says to sign in as a host, with a link to the account page", () => {
  assert.match(page.el("host-note").textContent, /^Sign in as a host to add a song\./);
  assert.equal(page.el("host-note").children[0]?.href, "account.html");
  assert.equal(page.el("host-note").hidden, false);
});

const submit = async () => {
  const event = await page.el("song-form").fire("submit");
  await settle();
  return event;
};

test("a finished song shows its stages, the play link and re-enables the button", async () => {
  fill();
  statuses = [{ status: "processing", stages: { upload: "complete", separation: "processing", melody: "pending", lyrics: "none", other: "weird" } }, { status: "completed", stages: { upload: "complete" } }];
  const event = await submit();
  assert.equal(event.defaultPrevented, true);
  assert.deepEqual(sent, [{ url: "/api/v1/songs", headers: [] }]);
  assert.equal(page.el("upload-bar").value, 1, "the whole job is done");
  assert.equal(page.el("play-link").href, "player.html?id=s%201");
  assert.equal(page.el("done").hidden, false);
  assert.equal(page.el("upload-label").textContent, "Done.");
  assert.equal(page.el("submit").disabled, false);
  assert.equal(page.el("error").textContent, "");
  assert.equal(page.el("stages").children[0]?.textContent, "Uploaded: done");
  assert.equal(page.el("stages").children[0]?.className, "done");
});

test("a failed song says so, lists the failing stage and the server's error", async () => {
  fill();
  statuses = [{ status: "failed", error: "boom", stages: { upload: "complete", separation: "error", melody: "pending" } }];
  await submit();
  assert.equal(page.el("upload-label").textContent, "Processing failed.");
  assert.equal(page.el("done").hidden, true);
  const items = page.el("stages").children;
  assert.deepEqual(items.map((li) => li.textContent), ["Uploaded: done", "Separating vocals: failed", "Finding the notes: waiting", "boom"]);
  assert.deepEqual(items.map((li) => li.className), ["done", "failed", "", "failed"]);
  assert.equal(page.el("progress").hidden, false);
});

// design audit I2: the bar read as full after the upload, while separating could take minutes with nothing moving
test("the bar follows the whole job, and a running step counts its time against the usual", async () => {
  fill(); // fast quality
  seen.length = 0;
  statuses = [
    { status: "processing", progress: 50, stages: { upload: "complete", separation: "processing", melody: "pending" } },
    { status: "processing", progress: 50, stages: { upload: "complete", separation: "processing", melody: "pending" } },
    { status: "completed", progress: 100, stages: { upload: "complete", separation: "complete", melody: "complete" } },
  ];
  await submit();
  assert.equal(seen[0]?.bar, 0.05, "uploaded, nothing processed yet: not a full bar");
  assert.equal(seen[1]?.bar, 0.5);
  assert.equal(seen[1]?.stages[1], "Separating vocals: working, 0:00 so far (usually about 8 s per minute of song)");
  assert.equal(seen[2]?.stages[1], "Separating vocals: working, 1:05 so far (usually about 8 s per minute of song)");
});

test("at the end the song can be sung now, or another one added", async () => {
  const html = readFileSync(new URL("../add.html", import.meta.url), "utf8");
  const done = /<p id="done" hidden>(.*?)<\/p>/.exec(html)?.[1] ?? "";
  assert.match(done, /<a id="play-link" href="#">Sing it now<\/a>/);
  assert.match(done, /<a id="add-another" href="add\.html">Add another<\/a>/);
  assert.match(html, /<p id="next-step" hidden>/, "what to try next shows only after a failure");
  fill();
  statuses = [{ status: "completed", progress: 100, stages: { upload: "complete" } }];
  await submit();
  assert.equal(page.el("done").hidden, false);
  assert.equal(page.el("next-step").hidden, true);
});

test("a failed song says what to try next", async () => {
  fill();
  statuses = [{ status: "failed", error: "boom", stages: { upload: "complete", separation: "error" } }];
  await submit();
  assert.equal(page.el("next-step").hidden, false);
  assert.equal(page.el("next-step").textContent, "Try another file or the other quality. A host can also try this song again from the player's song list.");
});

test("a form problem shows its message and the button comes back", async () => {
  fill(".txt".padStart(5, "x"));
  await submit();
  assert.match(page.el("error").textContent, /Audio must be one of/);
  assert.equal(page.el("submit").disabled, false);
  page.el("title").value = " ";
  await submit();
  assert.equal(page.el("error").textContent, "A title is required.");
});

test("an upload that fails shows the server's reason; a non-Error is shown as text", async () => {
  fill();
  uploadResult = { status: 401, text: "{}" };
  await submit();
  assert.equal(page.el("error").textContent, "Sign in as a host to add a song.");
  uploadResult = "error";
  await submit();
  assert.equal(page.el("error").textContent, "Network error while uploading.");
  uploadResult = { status: 200, text: JSON.stringify({ song_id: "x" }) };
  setGlobal("fetch", () => Promise.reject("plain text"));
  await submit();
  assert.equal(page.el("error").textContent, "plain text");
});

import { test } from "node:test";
import assert from "node:assert/strict";
import { installPage, setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";

const page = installPage(
  ["song-form", "error", "submit", "title", "artist", "quality", "audio", "lyrics", "progress", "done", "upload-bar", "api-key-box", "api-key", "upload-label", "play-link", "stages"],
);
let statuses: unknown[] = [];
let uploadResult: { status: number; text: string } | "error" = { status: 200, text: JSON.stringify({ song_id: "s 1" }) };
const sent: { url: string; key: string }[] = [];

class FakeXhr {
  upload: { onprogress: ((e: { lengthComputable: boolean; loaded: number; total: number }) => void) | null } = { onprogress: null };
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  status = 0;
  responseText = "";
  private url = "";
  private key = "";
  open(_method: string, url: string): void {
    this.url = url;
  }
  setRequestHeader(_name: string, value: string): void {
    this.key = value;
  }
  send(): void {
    sent.push({ url: this.url, key: this.key });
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
  page.el("api-key").value = "k";
}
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
  assert.deepEqual(sent, [{ url: "/api/v1/songs", key: "k" }]);
  assert.equal(page.el("upload-bar").value, 0.25);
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
  assert.equal(page.el("error").textContent, "The API key was rejected.");
  uploadResult = "error";
  await submit();
  assert.equal(page.el("error").textContent, "Network error while uploading.");
  uploadResult = { status: 200, text: JSON.stringify({ song_id: "x" }) };
  setGlobal("fetch", () => Promise.reject("plain text"));
  await submit();
  assert.equal(page.el("error").textContent, "plain text");
});

// The song entry page for a signed-in host: no API key to type, the upload goes on the host's session.
import { test } from "node:test";
import assert from "node:assert/strict";
import { installPage, setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";

const page = installPage(
  ["song-form", "error", "submit", "title", "artist", "quality", "audio", "lyrics", "progress", "done", "upload-bar", "api-key-box", "api-key", "upload-label", "play-link", "stages"],
);
page.el("api-key").setAttribute("required", ""); // as in index.html
const headers: Record<string, string>[] = [];

class FakeXhr {
  upload: { onprogress: ((e: { lengthComputable: boolean; loaded: number; total: number }) => void) | null } = { onprogress: null };
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  status = 0;
  responseText = "";
  private sent: Record<string, string> = {};
  open(): void {}
  setRequestHeader(name: string, value: string): void {
    this.sent[name] = value;
  }
  send(): void {
    headers.push(this.sent);
    queueMicrotask(() => {
      this.status = 201;
      this.responseText = JSON.stringify({ song_id: "s1" });
      this.onload?.();
    });
  }
}
setGlobal("XMLHttpRequest", FakeXhr);
setGlobal(
  "fetch",
  fetchStub((url) => (url === "/api/v1/me" ? reply({ player_id: "p", name: "Ann", host: true }) : reply({ status: "completed", stages: { upload: "complete" } }))),
);
setGlobal("setTimeout", (fn: () => void) => setImmediate(fn));

await import("../js/entry.js");
await settle();

test("a signed-in host is not asked for the API key", () => {
  assert.equal(page.el("api-key-box").hidden, true);
  assert.equal(page.el("api-key").attributes.required, undefined, "the browser must not demand the hidden field");
});

test("a host's upload goes on the session, without a key", async () => {
  page.el("title").value = "Invented Song";
  page.el("audio").files = [new File(["x"], "song.mp3")];
  page.el("lyrics").files = [];
  await page.el("song-form").fire("submit");
  await settle();
  assert.deepEqual(headers, [{}]);
  assert.equal(page.el("upload-label").textContent, "Done.");
});

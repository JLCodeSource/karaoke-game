// The "Your music" page for a signed-in host: no API key to type, the import goes on the host's session.
import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { installMusicPage } from "./fake-music.ts";
import { memoryStorage, must, reply } from "./helpers.ts";

const page = installMusicPage();
setGlobal("sessionStorage", memoryStorage({}));

const files = [{ file_id: 1, path: "a/one.mp3", title: "One" }];
const calls: { url: string; init?: RequestInit }[] = [];
setGlobal("fetch", async (url: string, init?: RequestInit) => {
  calls.push({ url, init });
  if (url === "/api/v1/me") return reply({ player_id: "p", name: "Ann", host: true });
  if (url.endsWith("/music/files/import")) return reply({ results: [{ file_id: 1, path: "a/one.mp3", song_id: "s-1", reason: null, status: "imported" }] });
  return reply({ configured: true, total: 1, files });
});

await import("../js/music-page.js");
await settle(5);

test("a signed-in host is not asked for the API key", () => {
  assert.equal(page.el("import-key").hidden, true);
});

test("a host's import goes on the session, without a key", async () => {
  const pick = must(page.el("music-rows").children[0]?.children[5]?.children[0]);
  pick.checked = true;
  await pick.fire("change");
  await page.el("import-selected").fire("click");
  await settle(10);
  const imports = calls.filter((c) => c.url === "/api/v1/music/files/import");
  assert.deepEqual(
    imports.map((c) => new Headers(c.init?.headers).get("X-API-Key")),
    [null],
  );
  assert.equal(page.el("status").textContent, "1 imported");
});

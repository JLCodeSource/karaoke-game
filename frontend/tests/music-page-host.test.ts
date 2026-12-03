// The "Your music" page for a signed-in host: no API key to type, the import goes on the host's session.
import { test } from "node:test";
import assert from "node:assert/strict";
import { installPage, setGlobal, settle } from "./fake-dom.ts";
import { memoryStorage, must, reply } from "./helpers.ts";

const page = installPage(["filter", "find-all", "status", "not-set", "music-table", "music-rows", "import-selected", "select-all", "import-key"], {
  "find-all": "button",
  filter: "input",
  "import-selected": "button",
  "select-all": "input",
  "import-key": "input",
});
setGlobal("sessionStorage", memoryStorage({}));

const files = [{ path: "a/one.mp3", title: "One" }];
const calls: { url: string; init?: RequestInit }[] = [];
setGlobal("fetch", async (url: string, init?: RequestInit) => {
  calls.push({ url, init });
  if (url === "/api/v1/me") return reply({ player_id: "p", name: "Ann", host: true });
  if (url.endsWith("/music/import")) return reply({ results: [{ path: "a/one.mp3", song_id: "s-1", reason: null, status: "imported" }] });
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
  const imports = calls.filter((c) => c.url === "/api/v1/music/import");
  assert.deepEqual(
    imports.map((c) => new Headers(c.init?.headers).get("X-API-Key")),
    [null],
  );
  assert.equal(page.el("status").textContent, "1 imported");
});

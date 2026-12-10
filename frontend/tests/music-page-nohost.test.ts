// The "Your music" page without a host's session: importing says to sign in as a host, and sends nothing.
import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { installMusicPage } from "./fake-music.ts";
import { memoryStorage, must, reply } from "./helpers.ts";

const page = installMusicPage();
const session = memoryStorage({});
setGlobal("sessionStorage", session);

const calls: string[] = [];
setGlobal("fetch", async (url: string) => {
  calls.push(url);
  if (url === "/api/v1/me") return reply({}, { status: 401 });
  return reply({ configured: true, total: 1, files: [{ file_id: 1, path: "a/one.mp3", title: "One" }] });
});

await import("../js/music-page.js");
await settle(5);

test("importing without a host session says to sign in as a host, with a link, and sends nothing", async () => {
  const pick = must(page.el("music-rows").children[0]?.children[5]?.children[0]);
  pick.checked = true;
  await pick.fire("change");
  await page.el("import-selected").fire("click");
  await settle(10);
  assert.match(page.el("status").textContent, /^Sign in as a host to import songs\./);
  assert.equal(page.el("status").children[0]?.href, "account.html");
  assert.equal(calls.includes("/api/v1/music/files/import"), false);
  assert.equal(session.data.size, 0);
});

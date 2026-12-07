// The player for a signed-in host: "Get word timing" needs no API key, the host's session carries it.
import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";
import { installPlayer, songPayload } from "./player-page.ts";

const player = installPlayer("?id=s1");
const { page } = player;
const keys: (string | null)[] = [];
setGlobal("navigator", {});
setGlobal(
  "fetch",
  fetchStub((url, init) => {
    if (url === "/songs/s1") return reply(songPayload());
    if (url === "/api/v1/me") return reply({ player_id: "p1", name: "Ann", host: true });
    if (url.includes("lrclib-words")) {
      keys.push(new Headers(init?.headers).get("X-API-Key"));
      return reply({ record_id: 1, fit: "exact", lines: 2, words: 9 });
    }
    return reply({}, { status: 404 });
  }),
);
await import("../js/app.js");
await settle();

test("a signed-in host is not asked for the API key", () => {
  assert.equal(page.el("word-timing").hidden, false);
  assert.equal(page.el("word-timing-key").hidden, true);
});

test("a host's Get word timing goes on the session, without a key", async () => {
  await page.el("word-timing-get").fire("click");
  await settle();
  assert.deepEqual(keys, [null]);
  assert.match(page.el("word-timing-result").textContent, /^Word timing found: 9 words in 2 lines/);
});

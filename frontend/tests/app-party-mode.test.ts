// In the party screen's address, app.js does nothing by itself: the party screen starts a player for each turn.
import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";
import { installPlayer } from "./player-page.ts";

const player = installPlayer("?mode=party&debug=1");
const replaced: string[] = [];
setGlobal("location", { ...player.location, replace: (url: string) => void replaced.push(url) });
const asked: string[] = [];
setGlobal(
  "fetch",
  fetchStub((url) => {
    asked.push(url);
    return reply({}, { status: 404 });
  }),
);
await import("../js/app.js");
await settle();

test("app.js in party mode neither moves the page nor loads a song", () => {
  assert.deepEqual(replaced, []);
  assert.deepEqual(asked.filter((url) => url.startsWith("/songs")), []);
});

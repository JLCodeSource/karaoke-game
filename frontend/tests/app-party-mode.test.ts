// player.html?mode=party is the party screen's other address.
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

test("asking the player for party mode opens the party screen, and loads nothing first", () => {
  assert.deepEqual(replaced, ["tv.html?debug=1"]);
  assert.deepEqual(asked.filter((url) => url.startsWith("/songs")), []);
});

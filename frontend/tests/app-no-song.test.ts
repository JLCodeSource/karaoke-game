// The player opened with no song: the library runs the night, so that is where it goes.
import { test } from "node:test";
import assert from "node:assert/strict";
import { setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";
import { installPlayer } from "./player-page.ts";

const player = installPlayer("");
const replaced: string[] = [];
setGlobal("location", { ...player.location, replace: (url: string) => void replaced.push(url) });
setGlobal("fetch", fetchStub(() => reply({}, { status: 404 })));
await import("../js/app.js");
await settle();

test("a player with no song to sing goes to the library", () => {
  assert.deepEqual(replaced, ["./"]);
});

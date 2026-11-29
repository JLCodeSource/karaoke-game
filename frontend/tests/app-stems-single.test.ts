// A song with one option (or a server that cannot say) gets no selector.
import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";
import { installPlayer, songPayload } from "./player-page.ts";

const { page } = installPlayer("?id=s1");
manualTimers();
setGlobal("navigator", {});
setGlobal(
  "fetch",
  fetchStub((url) => {
    if (url === "/songs/s1") return reply(songPayload());
    if (url === "/api/v1/songs/s1/stems") return reply({ active: "high", options: ["high"] });
    return reply({}, { status: 404 });
  }),
);
await import("../js/app.js");
await settle();

test("one option is no choice: the selector stays hidden", () => {
  assert.equal(page.el("stems-box").hidden, true);
  assert.equal(page.el("stems").options.length, 0);
});

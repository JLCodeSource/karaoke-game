// The party screen's Solo mode link takes the song on stage with it.
import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";
import { installTvPage } from "./tv-page-fake.ts";

const page = installTvPage();
manualTimers();
setGlobal(
  "fetch",
  fetchStub((url) => {
    if (url === "/api/v1/queue") return reply({ version: 1, turns: [{ entry_id: "a", song_id: "s-a", title: "Song a", artist: null, singers: ["Ann"], status: "singing" }] });
    return reply({}, { status: 404 });
  }),
);
setGlobal("EventSource", class { addEventListener(): void {} close(): void {} });
setGlobal("window", { addEventListener: () => {} });
setGlobal("location", { search: "", origin: "http://tv.test" });
setGlobal("navigator", {});
await import("../js/tv-page.js");
await settle();

test("the link opens the song on stage in the solo player, before the night is even started", () => {
  assert.equal(page.el("tv-solo").href, "player.html?id=s-a&singer=Ann");
});

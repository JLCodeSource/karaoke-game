// The player opened with ?debug=pitch keeps the flag through the song list's links and the queue's next turn,
// so the run is traced after a song is chosen (pf-2vj).
import { test } from "node:test";
import assert from "node:assert/strict";
import { manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";
import { installPlayer } from "./player-page.ts";

const player = installPlayer("?debug=pitch");
const { page } = player;
manualTimers();
class FakeEventSource {
  addEventListener(): void {}
  close(): void {}
}
setGlobal("EventSource", FakeEventSource);
setGlobal("navigator", {});
const next = { entry_id: "e2", song_id: "s2", title: "Beta", singers: ["Cy"], status: "waiting" };
setGlobal(
  "fetch",
  fetchStub((url) => {
    if (url === "/api/v1/me") return reply({}, { status: 401 });
    if (url === "/api/v1/queue") return reply({ version: 1, turns: [next] });
    if (url === "/api/v1/queue/next") return reply({ turn: next });
    if (url.startsWith("/api/v1/songs?")) return reply([{ song_id: "a b", title: "Alpha", status: "completed", has_lyrics: true, created_at: 2 }]);
    return reply({}, { status: 404 });
  }),
);
await import("../js/app.js");
await settle();

test("a song-list link keeps ?debug=pitch", () => {
  assert.equal(page.el("song-list").children[0]?.querySelector("a")?.href, "?id=a%20b&debug=pitch");
});
test("opening the next turn keeps ?debug=pitch", async () => {
  await page.el("queue-start").fire("click");
  await settle();
  assert.equal(player.location.href, "?id=s2&singer=Cy&queue=1&debug=pitch");
});

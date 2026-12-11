// A phone with a signed-in singer queues songs for that singer unless it says otherwise.
import { test } from "node:test";
import assert from "node:assert/strict";
import { installPage, manualTimers, setGlobal, settle } from "./fake-dom.ts";
import { fetchStub, reply } from "./helpers.ts";

const ids = ["remote-who", "remote-song", "remote-next", "remote-queue", "remote-queue-empty", "remote-form", "remote-search", "remote-singers", "remote-fair", "remote-results", "remote-results-empty", "remote-notice", "remote-problem", "remote-add-mic", "remote-disconnect", "remote-duet", "remote-takeover", "remote-asking", "remote-asking-text", "remote-allow", "remote-refuse"];
const page = installPage(ids, { "remote-singers": "input", "remote-search": "input", "remote-fair": "input" });
manualTimers(); // the TV desk's heartbeat must not keep the test running
setGlobal(
  "fetch",
  fetchStub((url) => {
    if (url === "/api/v1/me") return reply({ player_id: "p1", name: "Ann" });
    if (url === "/api/v1/queue") return reply({ version: 1, turns: [] });
    if (url.startsWith("/api/v1/songs")) return reply([]);
    return reply({}, { status: 404 });
  }),
);
setGlobal("location", { assign: () => {} });
setGlobal(
  "EventSource",
  class {
    addEventListener(): void {}
    close(): void {}
  },
);

await import("../js/remote-page.js");
await settle();

test("who sings starts as the signed-in singer", () => {
  assert.equal(page.el("remote-singers").value, "Ann");
});

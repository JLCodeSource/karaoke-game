// A phone joins a turn that is already playing, as a duet voice or to compete: its seat says which, and says nothing
// again when it leaves the turn.
import { test } from "node:test";
import assert from "node:assert/strict";
import { fakeImpls, FakeSocket, fakeStream } from "./fake-rtc.ts";
import { joinAsPhone } from "../js/phone.js";

test("the phone joins a turn as a duet voice or to compete, and leaves it", async () => {
  const mediaDevices = { getUserMedia: async () => fakeStream(["audio"]) } as unknown as MediaDevices;
  const session = await joinAsPhone({ room: "r", token: "t", origin: "https://x", mediaDevices, onState() {}, ...fakeImpls });
  const socket = FakeSocket.last;
  session.setJoin("duet");
  assert.deepEqual(socket.sent.at(-1), { type: "seat", join: "duet" });
  session.setJoin("compete");
  assert.deepEqual(socket.sent.at(-1), { type: "seat", join: "compete" });
  session.setJoin("");
  assert.deepEqual(socket.sent.at(-1), { type: "seat", join: "" });
});

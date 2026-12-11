import { test } from "node:test";
import assert from "node:assert/strict";
import { settle } from "./fake-dom.ts";
import { fakeImpls, FakePc, FakeSocket, fakeStream } from "./fake-rtc.ts";
import { brokenStorage, memoryStorage } from "./helpers.ts";
import { joinAsPhone, roomSocketUrl, type PhoneState } from "../js/phone.js";
import { createRejoinStore, type RejoinStore } from "../js/rejoin.js";

const mediaDevices = { getUserMedia: async () => fakeStream(["audio"]) } as unknown as MediaDevices;

async function join(storage: Parameters<typeof joinAsPhone>[0]["storage"], room = "r") {
  const states: PhoneState[] = [];
  await joinAsPhone({ ...fakeImpls, room, token: "t", origin: "https://192.0.2.10", onState: (s) => states.push(s), mediaDevices, storage });
  return { states, socket: FakeSocket.last };
}

test("the socket url carries the resume secret only when there is one", () => {
  assert.equal(roomSocketUrl("https://192.0.2.10", "r", "phone", "t"), "wss://192.0.2.10/api/v1/phone/rooms/r/ws?role=phone&token=t");
  assert.equal(roomSocketUrl("https://192.0.2.10", "r", "phone", "t", "s e"), "wss://192.0.2.10/api/v1/phone/rooms/r/ws?role=phone&token=t&resume=s+e");
});

test("phone: the secret the server sends first is kept in the page's storage for that room, and is not a peer event", async () => {
  const storage = memoryStorage();
  const { states, socket } = await join(storage);
  assert.doesNotMatch(socket.url, /resume=/, "the first join has no secret to show");
  socket.receive({ type: "resume", secret: "s3cret" });
  await settle();
  assert.equal(storage.data.get("phone-resume:r"), "s3cret");
  assert.deepEqual(states, ["waiting"]);
  assert.equal(FakePc.all.length, 0, "a secret is not a reason to offer");
});

test("phone: a stored secret is shown when joining again, for the same room only", async () => {
  const storage = memoryStorage({ "phone-resume:r": "s3cret" });
  assert.match((await join(storage)).socket.url, /&token=t&resume=s3cret$/);
  assert.doesNotMatch((await join(storage, "other")).socket.url, /resume=/);
});

test("phone: storage that is missing or throws does not stop the phone joining", async () => {
  assert.doesNotMatch((await join(null)).socket.url, /resume=/);
  const { socket, states } = await join(brokenStorage);
  socket.receive({ type: "resume", secret: "s" });
  await settle();
  assert.deepEqual(states, ["waiting"]);
});

test("phone: a second scan while another phone is live is told so, not that the link expired", async () => {
  const { states, socket } = await join(memoryStorage());
  socket.onclose?.({ code: 4423 });
  assert.deepEqual(states, ["waiting", "taken"]);
});

async function joinKeeping(rejoin: RejoinStore, room = "r", storage = memoryStorage()) {
  const session = await joinAsPhone({ ...fakeImpls, room, token: "t", origin: "https://192.0.2.10", onState: () => {}, mediaDevices, storage, rejoin });
  return { session, socket: FakeSocket.last };
}

test("phone: the seat it is given is kept for later, and a tab with no secret of its own shows it", async () => {
  const rejoin = createRejoinStore(memoryStorage());
  const first = await joinKeeping(rejoin);
  first.socket.receive({ type: "resume", secret: "s3cret" });
  await settle();
  assert.deepEqual(rejoin.load(), { room: "r", token: "t", secret: "s3cret" });
  first.session.stop();
  assert.deepEqual(rejoin.load(), { room: "r", token: "t", secret: "s3cret" }, "Stop or Disconnect keeps the seat");
  assert.match((await joinKeeping(rejoin)).socket.url, /&resume=s3cret$/);
  assert.doesNotMatch((await joinKeeping(rejoin, "other")).socket.url, /resume=/);
});

test("phone: a seat the server refuses is forgotten, a dropped connection is not a refusal", async () => {
  for (const [code, kept] of [[4401, false], [4404, false], [4410, false], [4423, false], [1006, true]] as const) {
    const rejoin = createRejoinStore(memoryStorage());
    const { session, socket } = await joinKeeping(rejoin);
    socket.receive({ type: "resume", secret: "s3cret" });
    await settle();
    socket.onclose?.({ code });
    assert.equal(rejoin.load() !== null, kept, `close ${code}`);
    session.stop();
  }
});

import { test } from "node:test";
import assert from "node:assert/strict";
import { settle } from "./fake-dom.ts";
import { FakePc, FakeSocket, fakeStream } from "./fake-rtc.ts";
import { joinAsPhone, roomSocketUrl, type PhoneState } from "../js/phone.js";

const impls = { WebSocketImpl: FakeSocket as unknown as typeof WebSocket, RTCPeerConnectionImpl: FakePc as unknown as typeof RTCPeerConnection };
const mediaDevices = { getUserMedia: async () => fakeStream(["audio"]) } as unknown as MediaDevices;

/** A page's session storage: the phone keeps its resume secret there, per room. */
function memoryStorage(initial: Record<string, string> = {}) {
  const items = new Map(Object.entries(initial));
  return {
    items,
    getItem: (key: string) => items.get(key) ?? null,
    setItem: (key: string, value: string) => void items.set(key, value),
  };
}

async function join(storage: Parameters<typeof joinAsPhone>[0]["storage"], room = "r") {
  const states: PhoneState[] = [];
  await joinAsPhone({ ...impls, room, token: "t", origin: "https://192.0.2.10", onState: (s) => states.push(s), mediaDevices, storage });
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
  assert.equal(storage.items.get("phone-resume:r"), "s3cret");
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
  const broken = {
    getItem: () => {
      throw new Error("blocked");
    },
    setItem: () => {
      throw new Error("blocked");
    },
  };
  const { socket, states } = await join(broken);
  socket.receive({ type: "resume", secret: "s" });
  await settle();
  assert.deepEqual(states, ["waiting"]);
});

test("phone: a second scan while another phone is live is told so, not that the link expired", async () => {
  const { states, socket } = await join(memoryStorage());
  socket.onclose?.({ code: 4423 });
  assert.deepEqual(states, ["waiting", "taken"]);
});

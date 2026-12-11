// In TV mode (the player framed by tv.html) the phone box sends the singer's video to the TV page by itself, and joins
// the phone room the TV page keeps for the night rather than opening one per turn.
import { test } from "node:test";
import assert from "node:assert/strict";
import { installPage, setGlobal, settle } from "./fake-dom.ts";
import { FakeMediaStream, FakePc, FakeSocket, fakeStream } from "./fake-rtc.ts";
import { fetchStub, roomReply } from "./helpers.ts";
import { setupPhoneBox } from "../js/phone-box.js";
import type { PhoneRoom } from "../js/phone.js";

const page = installPage(["phone", "phone-status", "phone-video", "phone-qr", "phone-link", "phone-box", "status"], { phone: "button", "phone-video": "video" });
const shown: (MediaStream | null)[] = [];
let nightRoom: PhoneRoom | null = null; // what the TV page keeps for the night
let newSinger = false; // the TV page's say: this turn's singer is not the last one's
let asked: { show: boolean; fresh: boolean } = { show: false, fresh: false }; // the TV page's say on the mic code
let hearAsk: ((code: { show: boolean; fresh: boolean }) => void) | null = null; // the player in the frame, listening
const joined: boolean[] = []; // what the player told the TV page about a phone joining
const healths: string[] = []; // ... and about its media stopping
const tv = {
  karaokeTvVideo: { show: (stream: MediaStream | null) => void shown.push(stream) },
  karaokeTvPhoneRoom: {
    get: () => nightRoom,
    set: (room: PhoneRoom | null) => void (nightRoom = room),
    handover: () => [newSinger, (newSinger = false)][0],
    code: () => [asked, (asked = { ...asked, fresh: false })][0],
    onCode: (fn: (code: { show: boolean; fresh: boolean }) => void) => void (hearAsk = fn),
    joined: (on: boolean) => void joined.push(on),
    health: (health: string) => void healths.push(health),
  },
};
setGlobal("window", { parent: tv });
setGlobal("location", { origin: "https://game.test", search: "?id=s1&tv=1&fakemic=0" });
setGlobal("WebSocket", FakeSocket);
setGlobal("RTCPeerConnection", FakePc);
setGlobal("MediaStream", FakeMediaStream);
const opened: string[] = [];
setGlobal("fetch", fetchStub((url) => {
  opened.push(url);
  return roomReply();
}));

/** A turn starts: a new player in the frame (with the night's room as the TV page keeps it) presses Use phone. */
async function newTurn(): Promise<void> {
  page.el("phone").disabled = false;
  setupPhoneBox(() => {});
  await page.el("phone").fire("click");
}

test("a TV player sends the phone's video to the TV page, not to its own small preview", async () => {
  await newTurn();
  FakeSocket.last.receive({ type: "offer", description: { type: "offer", sdp: "x" } });
  await settle();
  const phone = fakeStream(["audio", "video"]);
  FakePc.last.ontrack?.({ streams: [phone] });
  assert.deepEqual(shown, [phone]);
  assert.equal(page.el("phone-video").hidden, true);
  FakeSocket.last.receive({ type: "peer", state: "left" });
  assert.deepEqual(shown, [phone, null]);
});

test("the first turn's player opens the night's room; the next turn's player joins it, so the singer's phone stays", async () => {
  nightRoom = null;
  opened.length = 0;
  await newTurn();
  assert.deepEqual(opened, ["/api/v1/phone/rooms"]);
  assert.deepEqual(nightRoom, { room: "r1", playerToken: "tk", joinUrl: "https://game.test/phone.html#room=r1&token=pt", qrSvg: "<svg/>" });
  await newTurn();
  assert.deepEqual(opened, ["/api/v1/phone/rooms"], "no second room");
  assert.equal(FakeSocket.last.url, "wss://game.test/api/v1/phone/rooms/r1/ws?role=player&token=tk&seats=1");
  assert.equal(page.el("phone-qr").children[0]?.tagName, "svg");
});

test("a night's room that has ended (the server closes with 4404) is let go, and the player opens a fresh one", async () => {
  nightRoom = { room: "r0", playerToken: "old", joinUrl: "https://game.test/phone.html#room=r0&token=x", qrSvg: "<svg/>" };
  opened.length = 0;
  await newTurn();
  assert.equal(FakeSocket.last.url, "wss://game.test/api/v1/phone/rooms/r0/ws?role=player&token=old&seats=1");
  FakeSocket.last.onclose?.({ code: 4404 });
  await settle();
  assert.deepEqual(opened, ["/api/v1/phone/rooms"]);
  assert.equal(nightRoom?.room, "r1");
  assert.equal(FakeSocket.last.url, "wss://game.test/api/v1/phone/rooms/r1/ws?role=player&token=tk&seats=1");
});

test("a turn with a new singer joins the night's room releasing the last singer's phone; the same singer's turn does not", async () => {
  nightRoom = { room: "r1", playerToken: "tk", joinUrl: "https://game.test/phone.html#room=r1&token=pt", qrSvg: "<svg/>" };
  newSinger = true;
  await newTurn();
  assert.equal(FakeSocket.last.url, "wss://game.test/api/v1/phone/rooms/r1/ws?role=player&token=tk&release=1&seats=1");
  await newTurn();
  assert.equal(FakeSocket.last.url, "wss://game.test/api/v1/phone/rooms/r1/ws?role=player&token=tk&seats=1");
});

/** The phone's media arrives: it has joined as a mic. */
async function phoneJoins(): Promise<void> {
  FakeSocket.last.receive({ type: "offer", description: { type: "offer", sdp: "x" } }); // the phone's media starts this player's connection
  await settle();
  FakePc.last.connectionState = "connected";
  FakePc.last.onconnectionstatechange?.();
  await settle();
}

test("on the TV the join code stays hidden until the TV page asks for a mic code", async () => {
  nightRoom = null;
  asked = { show: false, fresh: false };
  await newTurn();
  assert.equal(page.el("phone-box").hidden, true, "the room is open but its code is not shown");
  hearAsk?.({ show: true, fresh: false });
  assert.equal(page.el("phone-box").hidden, false);
  assert.equal(page.el("phone-qr").children[0]?.tagName, "svg");
});

test("a code the TV page was already showing is there as soon as the next turn's player opens", async () => {
  asked = { show: true, fresh: false };
  await newTurn();
  assert.equal(page.el("phone-box").hidden, false);
});

test("when a phone joins the code goes, and the TV page is told; when it leaves the code does not come back by itself", async () => {
  asked = { show: true, fresh: false };
  joined.length = 0;
  await newTurn();
  await phoneJoins();
  assert.equal(page.el("phone-box").hidden, true);
  assert.deepEqual(joined, [true]);
  FakeSocket.last.receive({ type: "peer", state: "left" });
  assert.deepEqual(joined, [true, false]);
  assert.equal(page.el("phone-box").hidden, true);
});

test("asking again opens a fresh room: a new code, and the phone in the old one is let go", async () => {
  nightRoom = null;
  asked = { show: true, fresh: false };
  opened.length = 0;
  await newTurn();
  const first = nightRoom as PhoneRoom | null;
  const oldSocket = FakeSocket.last;
  hearAsk?.({ show: true, fresh: true });
  await settle();
  assert.equal(oldSocket.closed, true);
  assert.deepEqual(opened, ["/api/v1/phone/rooms", "/api/v1/phone/rooms"]);
  assert.ok(nightRoom && first && nightRoom !== first, "the night keeps the new room");
  assert.equal(page.el("phone-box").hidden, false);
});

test("a phone that drops out is said on the player and to the TV page, and so is its return", async () => {
  asked = { show: false, fresh: false };
  healths.length = 0;
  await newTurn();
  await phoneJoins();
  FakeSocket.last.receive({ type: "peer", state: "left" });
  assert.deepEqual(healths, ["reconnecting"]);
  FakeSocket.last.receive({ type: "peer", state: "joined" });
  await phoneJoins();
  assert.deepEqual(healths, ["reconnecting", "back"]);
  assert.equal(page.el("phone-status").textContent, "Phone connected.");
});

test("a TV page that holds the call gives the player its link: no room or socket of the player's own", async () => {
  const asked: unknown[] = [];
  Object.assign(tv.karaokeTvPhoneRoom, {
    link: async (request: { room?: PhoneRoom; release?: boolean }) => {
      asked.push([request.room?.room, request.release]);
      return { room: nightRoom!, joinUrl: "https://game.test/phone.html#room=r1", qrSvg: "<svg/>", networkDelay: async () => 0, recordingState: () => {}, stop: () => {} };
    },
  });
  const [sockets, rooms] = [FakeSocket.all.length, opened.length];
  newSinger = true;
  await newTurn();
  await settle();
  assert.deepEqual(asked, [[nightRoom?.room, true]]);
  assert.deepEqual([FakeSocket.all.length, opened.length], [sockets, rooms]);
});

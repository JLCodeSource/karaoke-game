// The TV's link to the night's room for the turn's player (tv-room.ts): the room client is the real one, on fake sockets.
import { test } from "node:test";
import assert from "node:assert/strict";
import { fetchStub, reply } from "./helpers.ts";
import { fakeImpls, type FakePc, FakeSocket, fakeStream, fakeTrack, phoneJoins, streamOf } from "./fake-rtc.ts";
import type { Join } from "../js/phone.js";
import { openRoomClient } from "../js/room-client.js";
import { createTvRoom, type LinkRequest } from "../js/tv-room.js";

const settle = () => new Promise((resolve) => setTimeout(resolve, 5));
let opened = 0;
const fetchImpl = fetchStub(() => {
  opened++;
  return reply({ room: `r${opened}`, player_token: "pk", join_url: "https://x/phone.html#room=r&token=ph", qr_svg: "<svg/>" });
});
const phone = { id: "a", name: "", account: false, mic: true, video: false };

const tvRoom = () => createTvRoom({ openClient: (options) => openRoomClient({ ...options, fetchImpl, origin: "https://x", makeStream: streamOf, ...fakeImpls }), makeStream: streamOf });

/** A turn's player: what it hears from its link. */
function player(extra: Partial<LinkRequest> = {}) {
  const heard: string[] = [];
  const streams: MediaStream[] = [];
  const request: LinkRequest = {
    onStream: (stream) => {
      streams.push(stream);
      heard.push(`stream ${stream.getTracks().map((t) => t.kind).join("+")}`);
    },
    onState: (state) => heard.push(state),
    onHealth: (health) => heard.push(health),
    ...extra,
  };
  return { request, heard, streams };
}

const join = (): Promise<FakePc> => phoneJoins(FakeSocket.last, phone);

test("the player hears the phone join, send its sound and picture, and connect", async () => {
  const open = tvRoom();
  const one = player();
  const link = await open(one.request);
  assert.equal(link.joinUrl, "https://x/phone.html#room=r&token=ph");
  assert.equal(link.qrSvg, "<svg/>");
  await settle();
  const pc = await join();
  const media = fakeStream(["audio"]);
  pc.ontrack?.({ streams: [media] });
  media.addTrack(fakeTrack("video")); // the camera comes on
  media.emit("addtrack");
  pc.connect();
  assert.deepEqual(one.heard, ["waiting", "stream audio", "stream audio+video", "connected"]);
  assert.equal(one.streams[0], one.streams[1], "one stream, so the sound is not taken twice");
  assert.equal(await link.networkDelay(), 0.02);
});

test("the next turn's player of the same singer hears the phone at once, and the last player nothing more", async () => {
  const open = tvRoom();
  const one = player();
  const first = await open(one.request);
  await settle();
  const pc = await join();
  pc.ontrack?.({ streams: [fakeStream(["audio"])] });
  pc.connect();
  const socket = FakeSocket.last;
  const before = one.heard.length;
  const two = player({ room: first.room });
  await open(two.request);
  await settle();
  assert.deepEqual(two.heard, ["connected", "stream audio"]);
  assert.equal(FakeSocket.last, socket, "the same room, the same call");
  assert.equal(one.heard.length, before);
});

test("a new singer's player lets the last phone go, and hears nothing of it", async () => {
  const open = tvRoom();
  const first = await open(player().request);
  await settle();
  const pc = await join();
  const two = player({ room: first.room, release: true });
  await open(two.request);
  await settle();
  assert.equal(pc.closed, true);
  assert.match(FakeSocket.last.url, /release=1$/);
  assert.deepEqual(two.heard, []);
});

test("a phone that drops and comes back is told as reconnecting, then back", async () => {
  const open = tvRoom();
  const one = player();
  await open(one.request);
  await settle();
  (await join()).connect();
  one.heard.length = 0;
  FakeSocket.last.receive({ type: "peer", state: "left", seat: phone });
  (await join()).connect();
  assert.deepEqual(one.heard, ["reconnecting", "left", "waiting", "back", "connected"]);
});

test("recording is asked of the player and answered to the phone", async () => {
  const open = tvRoom();
  const asked: unknown[] = [];
  const link = await open(player({ onRecordingRequest: (request) => asked.push(request) }).request);
  await settle();
  await join();
  FakeSocket.last.receive({ type: "record", on: true, overlay: false, seat: "a" });
  await settle();
  assert.deepEqual(asked, [{ on: true, overlay: false }]);
  link.recordingState("on");
  assert.deepEqual(FakeSocket.last.sent.at(-1), { type: "record-state", state: "on", seat: "a" });
});

test("a player that asks for a fresh room gets one, and the old is left", async () => {
  const open = tvRoom();
  const first = await open(player().request);
  const socket = FakeSocket.last;
  first.stop();
  const second = await open(player().request);
  assert.notEqual(second.room.room, first.room.room);
  assert.equal(socket.closed, true);
});

test("a player whose page is gone does no harm", async () => {
  const open = tvRoom();
  await open(
    player({
      onState: () => {
        throw new Error("that page is gone");
      },
    }).request,
  );
  await settle();
  await assert.doesNotReject(join());
});

const named = (id: string, name: string, join: Join = "") => ({ id, name, account: true, mic: true, video: false, join });
/** A phone of this name joins and sends its sound; its sound is then connected. */
async function sings(id: string, name: string, join: Join = ""): Promise<MediaStream> {
  const pc = await phoneJoins(FakeSocket.last, named(id, name, join));
  const media = fakeStream(["audio"]);
  pc.ontrack?.({ streams: [media] });
  pc.connect();
  await settle();
  return media;
}

/** A turn's player that takes a second singer. */
function duetPlayer() {
  const feeds: (string | null)[] = [];
  const joins: (string | undefined)[] = [];
  const one = player({ onSecond: (feed) => (feeds.push(feed && `${feed.name} ${feed.audio.getTracks().length} ${feed.delay}`), joins.push(feed?.join)) });
  return { ...one, feeds, joins };
}

test("a duet: each singer's phone is theirs by name, whatever the order they joined", async () => {
  const room = tvRoom();
  room.singers(["Ann", "Bob"]);
  const one = duetPlayer();
  await room(one.request);
  await settle();
  const bob = await sings("a", "Bob");
  const ann = await sings("b", "Ann");
  assert.equal(one.streams.at(-1)?.getTracks()[0], ann.getTracks()[0], "the first singer's sound is the player's own");
  assert.deepEqual(one.feeds.at(-1), "Bob 1 0.02");
  assert.ok(bob);
});

test("a turn for one singer takes no second phone, until a duet is joined mid-song; it goes when they do", async () => {
  const room = tvRoom();
  room.singers(["Ann"]);
  const one = duetPlayer();
  await room(one.request);
  await settle();
  await sings("a", "Ann");
  await sings("b", "Bob");
  assert.deepEqual(one.feeds, []);
  room.singers(["Ann", "Bob"]);
  await settle();
  assert.deepEqual(one.feeds, ["Bob 1 0.02"]);
  FakeSocket.last.receive({ type: "peer", state: "left", seat: named("b", "Bob") });
  await settle();
  assert.deepEqual(one.feeds, ["Bob 1 0.02", null]);
  assert.ok(!one.heard.includes("left"), "the first singer's phone is still there");
});

test("the next turn's player of the same pair hears of the second singer at once", async () => {
  const room = tvRoom();
  room.singers(["Ann", "Bob"]);
  const first = await room(duetPlayer().request);
  await settle();
  await sings("a", "Ann");
  await sings("b", "Bob");
  const two = duetPlayer();
  await room({ ...two.request, room: first.room });
  await settle();
  assert.deepEqual(two.feeds, ["Bob 1 0.02"]);
});

/** The room's join-code requests (url and body) go to `calls`; the code it answers is Ann's. */
function codeRoom(calls: { url: string; body: unknown }[]) {
  const answer = fetchStub((url, init) => {
    calls.push({ url, body: JSON.parse(String(init?.body)) as unknown });
    return reply({ join_url: "https://x/phone.html#room=r1&token=ph&singer=Ann", qr_svg: "<svg id=ann/>" });
  });
  return createTvRoom({ openClient: (options) => openRoomClient({ ...options, fetchImpl, origin: "https://x", makeStream: streamOf, ...fakeImpls }), makeStream: streamOf, fetchImpl: answer });
}

test("a join code for a singer is asked of the room the TV holds, with its player token", async () => {
  const calls: { url: string; body: unknown }[] = [];
  const open = codeRoom(calls);
  await open(player().request);
  const code = await open.joinCode("Ann");
  assert.deepEqual(code, { joinUrl: "https://x/phone.html#room=r1&token=ph&singer=Ann", qrSvg: "<svg id=ann/>" });
  assert.deepEqual(calls, [{ url: `/api/v1/phone/rooms/r${opened}/join-code`, body: { token: "pk", singer: "Ann" } }]);
});

test("there is no join code before a player has opened the room", async () => {
  await assert.rejects(codeRoom([]).joinCode("Ann"), /No phone room yet/);
});

test("the player hears how the second singer joined: as a duet voice or to compete", async () => {
  const room = tvRoom();
  room.singers(["Ann", "Bob"]);
  const one = duetPlayer();
  await room(one.request);
  await settle();
  await sings("a", "Ann");
  await sings("b", "Bob", "compete");
  assert.deepEqual(one.joins, ["compete"]);
});

test("a second singer who taps Join mid-song is handed over again, saying how", async () => {
  const room = tvRoom();
  room.singers(["Ann", "Bob"]);
  const one = duetPlayer();
  await room(one.request);
  await settle();
  await sings("a", "Ann");
  await sings("b", "Bob");
  FakeSocket.last.receive({ type: "seat", seat: named("b", "Bob", "duet") });
  await settle();
  assert.deepEqual(one.joins, ["", "duet"]);
});

test("a phone that joins a one-singer turn as a duet voice or to compete becomes its second singer", async () => {
  const room = tvRoom();
  room.singers(["Ann"]);
  const one = duetPlayer();
  await room(one.request);
  await settle();
  await sings("a", "Ann");
  await sings("b", "Cy");
  assert.deepEqual(one.feeds, [], "a phone that has not joined the turn is nobody's second voice");
  FakeSocket.last.receive({ type: "seat", seat: named("b", "Cy", "compete") });
  await settle();
  assert.deepEqual(one.feeds, ["Cy 1 0.02"]);
  assert.deepEqual(one.joins, ["compete"]);
  FakeSocket.last.receive({ type: "seat", seat: named("b", "Cy", "") });
  await settle();
  assert.deepEqual(one.feeds, ["Cy 1 0.02", null], "leaving the turn takes them out of it");
});

test("the TV hears how many of the turn's singers have a microphone connected", async () => {
  const open = tvRoom();
  const counts: number[] = [];
  open.onMics((ready) => counts.push(ready));
  open.singers(["Ann", "Bob"]);
  await open(player().request);
  await settle();
  await sings("a", "Ann");
  assert.equal(counts.at(-1), 1);
  await sings("b", "Bob");
  assert.equal(counts.at(-1), 2);
  open.singers(["Cat", "Dee"]); // other names: the phones left in the room still fill the two parts
  assert.equal(counts.at(-1), 2);
});

test("freeing the room for the next singer lets every phone go, before their player starts", async () => {
  const open = tvRoom();
  const counts: number[] = [];
  open.onMics((ready) => counts.push(ready));
  open.release(); // no room yet: nothing to free
  await open(player().request);
  await settle();
  await sings("a", "Ann");
  open.release();
  assert.match(FakeSocket.last.url, /release=1$/);
  assert.equal(counts.at(-1), 0);
});

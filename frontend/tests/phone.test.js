import { test } from "node:test";
import assert from "node:assert/strict";
import { delayFromStats, joinAsPhone, openPhoneLink, parseJoinHash, roomSocketUrl } from "../js/phone.js";

test("socket URLs follow the page's scheme and carry the role and token", () => {
  assert.equal(roomSocketUrl("https://192.168.1.5:8443", "abc", "phone", "t k"), "wss://192.168.1.5:8443/api/v1/phone/rooms/abc/ws?role=phone&token=t+k");
  assert.equal(roomSocketUrl("http://localhost:5000", "abc", "player", "t"), "ws://localhost:5000/api/v1/phone/rooms/abc/ws?role=player&token=t");
});

test("the join link's fragment gives the room and token, or null", () => {
  assert.deepEqual(parseJoinHash("#room=r1&token=tk"), { room: "r1", token: "tk" });
  assert.equal(parseJoinHash("#room=r1"), null);
  assert.equal(parseJoinHash(""), null);
});

test("network delay is half the round trip plus the jitter buffer", () => {
  const reports = [
    { type: "candidate-pair", nominated: true, currentRoundTripTime: 0.02 },
    { type: "inbound-rtp", kind: "audio", jitterBufferDelay: 2, jitterBufferEmittedCount: 100 },
    { type: "inbound-rtp", kind: "video", jitterBufferDelay: 9, jitterBufferEmittedCount: 1 },
  ];
  assert.ok(Math.abs(delayFromStats(reports) - 0.03) < 1e-9);
  assert.equal(delayFromStats([]), 0);
});

/** A room relay like the server's, and a pair of connected fake peer connections, to run both sides' signalling. */
function world() {
  const sockets = {};
  class FakeSocket {
    constructor(url) {
      this.role = new URL(url).searchParams.get("role");
      sockets[this.role] = this;
      queueMicrotask(() => {
        const other = sockets[this.role === "phone" ? "player" : "phone"];
        if (other) {
          other.onmessage({ data: JSON.stringify({ type: "peer", state: "joined" }) });
          this.onmessage({ data: JSON.stringify({ type: "peer", state: "joined" }) });
        }
      });
    }
    send(text) {
      const other = sockets[this.role === "phone" ? "player" : "phone"];
      queueMicrotask(() => other.onmessage({ data: text }));
    }
    close() {
      const other = sockets[this.role === "phone" ? "player" : "phone"];
      delete sockets[this.role];
      other?.onmessage({ data: JSON.stringify({ type: "peer", state: "left" }) });
    }
  }
  const pcs = [];
  class FakePc {
    constructor() {
      pcs.push(this);
      this.tracks = [];
      this.connectionState = "new";
    }
    addTrack(track, stream) { this.tracks.push([track, stream]); }
    async createOffer() { return { type: "offer", sdp: "o" }; }
    async createAnswer() { return { type: "answer", sdp: "a" }; }
    async setLocalDescription(d) { this.localDescription = d; }
    async setRemoteDescription(d) {
      this.remote = d;
      if (d.type === "answer") this.onconnectionstatechange?.(Object.assign(this, { connectionState: "connected" }));
      if (d.type === "offer") {
        this.ontrack?.({ streams: ["the phone's stream"] });
        this.connectionState = "connected";
        this.onconnectionstatechange();
      }
    }
    async addIceCandidate() {}
    close() { this.closed = true; }
    async getStats() { return new Map([[1, { type: "candidate-pair", nominated: true, currentRoundTripTime: 0.04 }]]); }
  }
  return { WebSocketImpl: FakeSocket, RTCPeerConnectionImpl: FakePc, pcs };
}

const tick = () => new Promise((resolve) => setTimeout(resolve, 5));

test("the phone offers, the player answers and gets the stream; leaving is announced", async () => {
  const w = world();
  const states = { player: [], phone: [] };
  const streams = [];
  const fetchImpl = async () => ({ ok: true, json: async () => ({ room: "r1", player_token: "p", join_url: "https://x/phone.html#room=r1&token=t", qr_svg: "<svg/>" }) });
  const link = await openPhoneLink({ fetchImpl, origin: "https://x", onStream: (s) => streams.push(s), onState: (s) => states.player.push(s), ...w });
  assert.equal(link.qrSvg, "<svg/>");
  const mediaDevices = { getUserMedia: async () => ({ getTracks: () => [{ stop() {} }] }) };
  const phone = await joinAsPhone({ room: "r1", token: "t", video: false, origin: "https://x", mediaDevices, onState: (s) => states.phone.push(s), ...w });
  await tick();
  assert.deepEqual(streams, ["the phone's stream"]);
  assert.equal(states.player.at(-1), "connected");
  assert.equal(states.phone.at(-1), "connected");
  assert.equal(await link.networkDelay(), 0.02);
  phone.stop();
  await tick();
  assert.equal(states.player.at(-1), "left");
  link.stop();
});

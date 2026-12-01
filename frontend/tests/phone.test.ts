import { test } from "node:test";
import assert from "node:assert/strict";
import { fetchStub, reply } from "./helpers.ts";
import { delayFromStats, joinAsPhone, openPhoneLink, parseJoinHash, roomSocketUrl, type LinkState, type PhoneState, type StatsReport } from "../js/phone.js";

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
  const reports: StatsReport[] = [
    { type: "candidate-pair", nominated: true, currentRoundTripTime: 0.02 },
    { type: "inbound-rtp", kind: "audio", jitterBufferDelay: 2, jitterBufferEmittedCount: 100 },
    { type: "inbound-rtp", kind: "video", jitterBufferDelay: 9, jitterBufferEmittedCount: 1 },
  ];
  assert.ok(Math.abs(delayFromStats(reports) - 0.03) < 1e-9);
  assert.equal(delayFromStats([]), 0);
});

/** A room relay like the server's, and a pair of connected fake peer connections, to run both sides' signalling. */
function world(): { WebSocketImpl: typeof WebSocket; RTCPeerConnectionImpl: typeof RTCPeerConnection; pcs: object[] } {
  type Message = { data: string };
  const sockets: Record<string, FakeSocket | undefined> = {};
  class FakeSocket {
    role: string;
    onmessage: (message: Message) => void = () => {};
    onclose: ((event: { code: number }) => void) | null = null;
    constructor(url: string) {
      this.role = new URL(url).searchParams.get("role") ?? "";
      sockets[this.role] = this;
      queueMicrotask(() => {
        const other = sockets[this.role === "phone" ? "player" : "phone"];
        if (other) {
          other.onmessage({ data: JSON.stringify({ type: "peer", state: "joined" }) });
          this.onmessage({ data: JSON.stringify({ type: "peer", state: "joined" }) });
        }
      });
    }
    send(text: string): void {
      const other = sockets[this.role === "phone" ? "player" : "phone"];
      queueMicrotask(() => other?.onmessage({ data: text }));
    }
    close(): void {
      const other = sockets[this.role === "phone" ? "player" : "phone"];
      delete sockets[this.role];
      other?.onmessage({ data: JSON.stringify({ type: "peer", state: "left" }) });
    }
  }
  const pcs: object[] = [];
  class FakePc {
    tracks: [unknown, unknown][] = [];
    connectionState = "new";
    localDescription: unknown;
    remote: { type: string } | undefined;
    closed = false;
    ontrack: ((event: { streams: unknown[] }) => void) | null = null;
    onconnectionstatechange: (() => void) | null = null;
    onicecandidate: unknown = null;
    constructor() {
      pcs.push(this);
    }
    addTrack(track: unknown, stream: unknown): void {
      this.tracks.push([track, stream]);
    }
    async createOffer(): Promise<object> {
      return { type: "offer", sdp: "o" };
    }
    async createAnswer(): Promise<object> {
      return { type: "answer", sdp: "a" };
    }
    async setLocalDescription(d: unknown): Promise<void> {
      this.localDescription = d;
    }
    async setRemoteDescription(d: { type: string }): Promise<void> {
      this.remote = d;
      if (d.type === "answer") {
        this.connectionState = "connected";
        this.onconnectionstatechange?.();
      }
      if (d.type === "offer") {
        this.ontrack?.({ streams: ["the phone's stream"] });
        this.connectionState = "connected";
        this.onconnectionstatechange?.();
      }
    }
    async addIceCandidate(): Promise<void> {}
    close(): void {
      this.closed = true;
    }
    async getStats(): Promise<Map<number, object>> {
      return new Map([[1, { type: "candidate-pair", nominated: true, currentRoundTripTime: 0.04 }]]);
    }
  }
  return { WebSocketImpl: FakeSocket as unknown as typeof WebSocket, RTCPeerConnectionImpl: FakePc as unknown as typeof RTCPeerConnection, pcs };
}

const tick = () => new Promise((resolve) => setTimeout(resolve, 5));

test("the phone offers, the player answers and gets the stream; leaving is announced", async () => {
  const w = world();
  const states: { player: LinkState[]; phone: PhoneState[] } = { player: [], phone: [] };
  const streams: unknown[] = [];
  const fetchImpl = fetchStub(() => reply({ room: "r1", player_token: "p", join_url: "https://x/phone.html#room=r1&token=t", qr_svg: "<svg/>" }));
  const link = await openPhoneLink({ fetchImpl, origin: "https://x", onStream: (s) => void streams.push(s), onState: (s) => void states.player.push(s), ...w });
  assert.equal(link.qrSvg, "<svg/>");
  const mediaDevices = { getUserMedia: async () => ({ getTracks: () => [{ stop() {} }], getVideoTracks: () => [] }) } as unknown as MediaDevices;
  const phone = await joinAsPhone({ room: "r1", token: "t", video: false, origin: "https://x", mediaDevices, onState: (s) => void states.phone.push(s), ...w });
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

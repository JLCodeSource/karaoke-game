// Browser WebSocket and RTCPeerConnection stand-ins for the page tests: they record what the code did, and the test
// plays the other side by hand (`socket.receive(...)`, `pc.ontrack(...)`).

export class FakeSocket {
  static all: FakeSocket[] = [];
  url: string;
  sent: unknown[] = [];
  closed = false;
  onmessage: (message: { data: unknown }) => void = () => {};
  onclose: ((event: { code: number }) => void) | null = null;
  constructor(url: string) {
    this.url = url;
    FakeSocket.all.push(this);
  }
  send(text: string): void {
    this.sent.push(JSON.parse(text));
  }
  close(): void {
    this.closed = true;
  }
  /** The server relays this message to the page. */
  receive(message: object): void {
    this.onmessage({ data: JSON.stringify(message) });
  }
  static get last(): FakeSocket {
    const socket = FakeSocket.all.at(-1);
    if (!socket) throw new Error("no socket was opened");
    return socket;
  }
}

export class FakePc {
  static all: FakePc[] = [];
  connectionState = "new";
  localDescription: unknown = null;
  remote: unknown = null;
  candidates: unknown[] = [];
  tracks: unknown[] = [];
  closed = false;
  ontrack: ((event: { streams: unknown[] }) => void) | null = null;
  onicecandidate: ((event: { candidate: unknown }) => void) | null = null;
  onconnectionstatechange: (() => void) | null = null;
  constructor() {
    FakePc.all.push(this);
  }
  addTrack(track: unknown): void {
    this.tracks.push(track);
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
  async setRemoteDescription(d: unknown): Promise<void> {
    this.remote = d;
  }
  async addIceCandidate(c: unknown): Promise<void> {
    this.candidates.push(c);
  }
  async getStats(): Promise<Map<number, object>> {
    return new Map([[1, { type: "candidate-pair", nominated: true, currentRoundTripTime: 0.04 }]]);
  }
  close(): void {
    this.closed = true;
  }
  connect(): void {
    this.connectionState = "connected";
    this.onconnectionstatechange?.();
  }
  static get last(): FakePc {
    const pc = FakePc.all.at(-1);
    if (!pc) throw new Error("no peer connection was made");
    return pc;
  }
}

/** A MediaStream with these kinds of tracks (a `stop` count on each). */
export function fakeStream(kinds: readonly ("audio" | "video")[] = ["audio"]): MediaStream & { stopped: number } {
  const tracks = kinds.map((kind) => ({ kind, stops: 0, stop() { this.stops++; } }));
  const stream = {
    get stopped() {
      return tracks.reduce((sum, t) => sum + t.stops, 0);
    },
    getTracks: () => tracks,
    getVideoTracks: () => tracks.filter((t) => t.kind === "video"),
    getAudioTracks: () => tracks.filter((t) => t.kind === "audio"),
  };
  return stream as unknown as MediaStream & { stopped: number };
}

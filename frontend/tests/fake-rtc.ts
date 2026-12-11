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
  /** The page closes it: like a browser's socket, it reports that close afterwards (1005: no code given). */
  close(): void {
    if (this.closed) return;
    this.closed = true;
    queueMicrotask(() => this.onclose?.({ code: 1005 }));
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
  senders: { track: unknown; replaceTrack(next: unknown): Promise<void> }[] = [];
  signalingState = "stable";
  addTrack(track: unknown): { track: unknown; replaceTrack(next: unknown): Promise<void> } {
    this.tracks.push(track);
    const sender = {
      track,
      replaceTrack: async (next: unknown) => {
        this.tracks = this.tracks.map((t) => (t === sender.track ? next : t));
        sender.track = next;
      },
    };
    this.senders.push(sender);
    return sender;
  }
  removeTrack(sender: { track: unknown }): void {
    this.senders = this.senders.filter((s) => s !== sender);
    this.tracks = this.tracks.filter((t) => t !== sender.track);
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
  /** What getStats() answers; a test sets the media counters. */
  stats: object[] = [{ type: "candidate-pair", nominated: true, currentRoundTripTime: 0.04 }];
  async getStats(): Promise<Map<number, object>> {
    return new Map(this.stats.map((report, i) => [i + 1, report]));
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

/** A fake track of this kind (a `stops` count; `stop()` also ends it). */
export function fakeTrack(kind: "audio" | "video"): MediaStreamTrack & { stops: number } {
  const track = {
    kind,
    stops: 0,
    readyState: "live",
    stop() {
      track.stops++;
      track.readyState = "ended";
    },
  };
  return track as unknown as MediaStreamTrack & { stops: number };
}

/** A MediaStream with these kinds of tracks; tracks can be added and removed, and `stopped` counts every stop() so far. */
export function fakeStream(kinds: readonly ("audio" | "video")[] = ["audio"]): MediaStream & { stopped: number; emit(type: string): void } {
  let tracks: MediaStreamTrack[] = kinds.map(fakeTrack);
  const listeners: Record<string, (() => void)[]> = {};
  const all = [...(tracks as (MediaStreamTrack & { stops: number })[])];
  const stream = {
    get stopped() {
      return all.reduce((sum, t) => sum + t.stops, 0);
    },
    getTracks: () => [...tracks],
    getVideoTracks: () => tracks.filter((t) => t.kind === "video"),
    getAudioTracks: () => tracks.filter((t) => t.kind === "audio"),
    addTrack(track: MediaStreamTrack) {
      tracks.push(track);
      all.push(track as MediaStreamTrack & { stops: number });
    },
    removeTrack(track: MediaStreamTrack) {
      tracks = tracks.filter((t) => t !== track);
    },
    addEventListener(type: string, fn: () => void) {
      (listeners[type] ??= []).push(fn);
    },
    /** What the browser does when the other side adds or removes a track: run the "addtrack" / "removetrack" listeners. */
    emit(type: string) {
      (listeners[type] ?? []).forEach((fn) => fn());
    },
  };
  return stream as unknown as MediaStream & { stopped: number; emit(type: string): void };
}

/** What `new MediaStream(tracks)` makes in the tests: a fake stream holding exactly these tracks. */
export function streamOf(tracks: readonly MediaStreamTrack[]): MediaStream {
  const stream = fakeStream([]);
  tracks.forEach((track) => stream.addTrack(track));
  return stream;
}

/** Stands in for the browser's `MediaStream` class: `new FakeMediaStream(tracks)` is a fake stream holding those tracks. */
export class FakeMediaStream {
  constructor(tracks: readonly MediaStreamTrack[]) {
    return streamOf(tracks) as unknown as FakeMediaStream;
  }
}

/** The socket and peer connection fakes, as the `WebSocketImpl` and `RTCPeerConnectionImpl` the phone link takes. */
export const fakeImpls = { WebSocketImpl: FakeSocket as unknown as typeof WebSocket, RTCPeerConnectionImpl: FakePc as unknown as typeof RTCPeerConnection };

/** The phone of this seat joins the player's socket and offers its call; the player's end of it, once answered. */
export async function phoneJoins(socket: FakeSocket, seat: { id: string }): Promise<FakePc> {
  socket.receive({ type: "peer", state: "joined", seat });
  socket.receive({ type: "offer", description: { type: "offer", sdp: seat.id }, seat: seat.id });
  await new Promise((resolve) => setTimeout(resolve, 5));
  return FakePc.last;
}

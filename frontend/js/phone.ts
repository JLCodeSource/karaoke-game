// A phone as the microphone and camera. The player opens a room on the server (QR code with the join link), the phone
// page opens the same room, and the phone's tracks reach the player over WebRTC (LAN, no STUN/TURN). The server only
// relays the signalling (see karaoke_app/phone_routes.py). The player gets a plain MediaStream, the same kind a local
// getUserMedia gives, so `startMic(onFrame, { stream })` and the recorder (`createRecorder(stream)`) work on it as is.

import { pageStorage } from "./number-storage.js";
import { RAW_AUDIO } from "./mic-picker.js";
import type { RejoinStore } from "./rejoin.js";
import { CHECK_MS, createStallWatch, mediaCounters, STALL_MS, type MediaStats } from "./stall.js";

/** A phone's seat as the server describes it. */
export interface SeatInfo {
  id: string;
  name: string;
  account: boolean;
  mic: boolean;
  video: boolean;
  join: Join;
}

/** What the two pages say to each other through the server's relay. */
export type SignalMessage =
  | { type: "offer" | "answer"; description: RTCSessionDescriptionInit; fresh?: boolean } // fresh: a new call, not a change to this one
  | { type: "stall" | "recovered" } // player -> phone: its media stopped, or is moving again
  | { type: "candidate"; candidate: RTCIceCandidateInit }
  | ({ type: "record" } & RecordingRequest) // phone -> player: the singer agrees (or withdraws)
  | { type: "record-state"; state: RecordingState }; // player -> phone: where it stands

/** Where recording the performance stands, as the singer's phone shows it: not recorded ("off"), recorded ("on"), or asked
 * for but impossible because the turn has no account to keep it ("needs-account") or no host is signed in on the TV
 * ("needs-host"). */
export type RecordingState = "off" | "on" | "needs-account" | "needs-host";

/** What the singer's phone asks of the TV: the performance on video, with or without the lyrics and score. */
export interface RecordingRequest {
  on: boolean;
  overlay: boolean;
}

const RECORDING_STATES: readonly RecordingState[] = ["off", "on", "needs-account", "needs-host"];

export type LinkHealth = "reconnecting" | "back";
export type PeerState = "joined" | "left";
export type LinkState = "waiting" | "connected" | "left";
export type PhoneState = LinkState | "closed" | "refused" | "taken" | "released" | "reconnecting";

/** Where the phone page keeps its resume secret: `sessionStorage`, or a stand-in. */
export type ResumeStorage = Pick<Storage, "getItem" | "setItem">;

/** A room as the server opened it: what a player needs to join it again (a TV night keeps one for every turn). */
export interface PhoneRoom {
  room: string;
  playerToken: string;
  joinUrl: string;
  qrSvg: string;
}

export interface PhoneLink {
  /** The room this link is in: another turn's player can join it with `openPhoneLink({ room })`. */
  room: PhoneRoom;
  joinUrl: string;
  qrSvg: string;
  networkDelay(): Promise<number>;
  /** Tell the phone where recording stands, for it to show. */
  recordingState(state: RecordingState): void;
  stop(): void;
}

/** How a phone joins a turn already playing: a second voice of one performance, a rival, or not at all (""). */
export type Join = "" | "duet" | "compete";

export type CameraFacing = "user" | "environment";

export interface PhoneSession {
  stream: MediaStream;
  /** Sing into this microphone instead, from now on. Rejects when it cannot start, and the old one stays. */
  setMicrophone(deviceId: string): Promise<void>;
  /** Camera on or off (and which one), while the microphone stays connected. Rejects when the camera cannot start. */
  setCamera(on: boolean, facing?: CameraFacing): Promise<void>;
  /** Ask the TV to record this performance on video (or stop): only the singer's own tap does. */
  setRecording(on: boolean, overlay?: boolean): void;
  /** Join the turn already playing as a duet voice or to compete ("" leaves it again). */
  setJoin(how: Join): void;
  stop(): void;
}

/** The browser classes a link uses, replaceable in tests. */
interface Impls {
  RTCPeerConnectionImpl?: typeof RTCPeerConnection;
  WebSocketImpl?: typeof WebSocket | undefined;
}

interface SocketHandlers {
  /** `seat` comes with it on the player's side: which phone this is about. */
  onPeer: (state: PeerState, seat?: SeatInfo) => void;
  onMessage: (message: SignalMessage) => void | Promise<void>;
  onResume?: (secret: string) => void;
  onClose?: (code: number) => void;
  WebSocketImpl?: typeof WebSocket | undefined;
}

/** One entry of RTCPeerConnection.getStats() that delayFromStats reads. */
export interface StatsReport {
  type: string;
  kind?: string;
  nominated?: boolean;
  currentRoundTripTime?: number;
  jitterBufferEmittedCount?: number;
  jitterBufferDelay?: number;
}

const ROOMS_URL = "/api/v1/phone/rooms";
const RTC_CONFIG = { iceServers: [] }; // host candidates only: same network

/** `ws(s)://host/api/v1/phone/rooms/<room>/ws?role=...&token=...[&resume=...]` for a page at `origin`. */
export function roomSocketUrl(origin: string, room: string, role: string, token: string, resume?: string): string {
  const url = new URL(`${ROOMS_URL}/${encodeURIComponent(room)}/ws`, origin);
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  url.search = new URLSearchParams(resume ? { role, token, resume } : { role, token }).toString();
  return url.toString();
}

/** `{ room, token }` from the phone page's `#room=..&token=..`, or null when either is missing. */
export function parseJoinHash(hash: string): { room: string; token: string } | null {
  const params = new URLSearchParams(hash.replace(/^#/, ""));
  const room = params.get("room");
  const token = params.get("token");
  return room && token ? { room, token } : null;
}

/** One-way network delay (seconds) from getStats() reports: half the round trip plus the receiver's jitter buffer. */
export function delayFromStats(reports: Iterable<StatsReport>): number {
  let rtt = 0;
  let jitterBuffer = 0;
  for (const r of reports) {
    if (r.type === "candidate-pair" && r.nominated && typeof r.currentRoundTripTime === "number") rtt = r.currentRoundTripTime;
    if (r.type === "inbound-rtp" && r.kind === "audio" && (r.jitterBufferEmittedCount ?? 0) > 0) {
      jitterBuffer = (r.jitterBufferDelay ?? 0) / (r.jitterBufferEmittedCount ?? 1);
    }
  }
  return rtt / 2 + jitterBuffer;
}

// The close codes phone_routes.py sends on purpose, by its names for them.
const CLOSE_BAD_TOKEN = 4401;
/** The close code for a room that has ended or never was. */
export const CLOSE_NO_ROOM = 4404;
/** The phone's turn is over: the TV's player for the next singer released it. */
const CLOSE_RELEASED = 4410;
/** A second phone while the first is live. */
const CLOSE_TAKEN = 4423;

/** Another page showed this phone's resume secret and took its place. */
const CLOSE_REPLACED = 4409;
const CLOSE_BAD_ORIGIN = 4403;
const CLOSE_BAD_MESSAGE = 4400;
const CLOSE_TOO_BIG = 1009;

/** What the phone page says for each: a wrong token or ended room, a released phone, a second scan. */
const CLOSE_STATES: Readonly<Record<number, PhoneState>> = {
  [CLOSE_BAD_TOKEN]: "refused",
  [CLOSE_NO_ROOM]: "refused",
  [CLOSE_RELEASED]: "released",
  [CLOSE_TAKEN]: "taken",
};

/** Closes the server sends on purpose: joining again would not help. Any other close is a dropped connection. */
export const FINAL_CLOSES: ReadonlySet<number> = new Set([...Object.keys(CLOSE_STATES).map(Number), CLOSE_REPLACED, CLOSE_BAD_ORIGIN, CLOSE_BAD_MESSAGE, CLOSE_TOO_BIG]);
/** How long a dropped phone waits before joining again: doubling from the first wait, up to the longest. */
const RETRY_FIRST_MS = 1000;
const RETRY_LONGEST_MS = 15000;

/** A room's resume secret: read from `storage` once, and kept there and in memory (for a reconnect where storage is
 * blocked) whenever the server sends one. A browser that blocks storage still joins; a reload just cannot resume. */
function resumeSecret(storage: ResumeStorage | null, room: string): { value: string | undefined; keep(secret: string): void } {
  const key = `phone-resume:${room}`;
  let value: string | undefined;
  try {
    value = storage?.getItem(key) ?? undefined;
  } catch {
    value = undefined; // storage blocked
  }
  return {
    get value() {
      return value;
    },
    keep(secret) {
      value = secret;
      try {
        storage?.setItem(key, secret);
      } catch {
        // storage blocked: the secret lasts only as long as this page
      }
    },
  };
}

/** Opening a dropped socket again: each try waits twice as long as the last, up to the longest, until one works. */
export function createBackoff(): { later(open: () => void): void; worked(): void; cancel(): void } {
  let wait = RETRY_FIRST_MS;
  let timer: ReturnType<typeof setTimeout> | undefined;
  return {
    later(open) {
      timer = setTimeout(open, wait);
      wait = Math.min(wait * 2, RETRY_LONGEST_MS);
    },
    worked: () => void (wait = RETRY_FIRST_MS),
    cancel: () => clearTimeout(timer),
  };
}

/** The counters of `peer` for the media `stream` carries, one way. */
async function callCounters(peer: RTCPeerConnection, stream: MediaStream | null, direction: "inbound" | "outbound"): Promise<Record<string, number>> {
  const reports = [...(await peer.getStats()).values()] as MediaStats[];
  return mediaCounters(reports, direction, [...new Set((stream?.getTracks() ?? []).map((track) => track.kind))]);
}

/** A watch that repeats for as long as a call lasts must not hold the process open (Node's timers, as the tests run on,
 * can be told so; a browser's are plain numbers). */
function background(timer: ReturnType<typeof setTimeout> | ReturnType<typeof setInterval>): void {
  (timer as unknown as { unref?: () => void }).unref?.();
}

/** A socket that tells `onPeer("joined"|"left")` and `onMessage(object)`; `send(object)`; `close()`. */
export function openSocket(url: string, { onPeer, onMessage, onResume, onClose, WebSocketImpl = WebSocket }: SocketHandlers): { send(object: unknown): void; close(): void } {
  const socket = new WebSocketImpl(url);
  socket.onmessage = ({ data }) => {
    if (typeof data !== "string") return;
    const message = JSON.parse(data) as SignalMessage | { type: "peer"; state: PeerState; seat?: SeatInfo } | { type: "resume"; secret: string };
    if (message.type === "peer") onPeer(message.state, message.seat);
    else if (message.type === "resume") onResume?.(message.secret);
    else void onMessage(message);
  };
  socket.onclose = (event) => onClose?.(event.code);
  return { send: (object: unknown) => socket.send(JSON.stringify(object)), close: () => socket.close() };
}

/** Both sides' peer connection handlers: our ICE candidates go to the other page, and "connected" is announced. */
function wirePeer(peer: RTCPeerConnection, socket: { send(object: unknown): void }, onState: (state: "connected") => void): void {
  peer.onicecandidate = ({ candidate }) => candidate && socket.send({ type: "candidate", candidate });
  peer.onconnectionstatechange = () => peer.connectionState === "connected" && onState("connected");
}

/** A new room from the server. */
export async function openRoom(fetchImpl: typeof fetch): Promise<PhoneRoom> {
  const response = await fetchImpl(ROOMS_URL, { method: "POST" });
  if (!response.ok) throw new Error(`Could not open a phone link (${response.status})`);
  const body = (await response.json()) as { room: string; player_token: string; join_url: string; qr_svg: string };
  return { room: body.room, playerToken: body.player_token, joinUrl: body.join_url, qrSvg: body.qr_svg };
}

/** A stream handler that runs `onChange` now, and again whenever the phone adds or removes a track (its camera). */
export function followTracks(onChange: (stream: MediaStream) => void): (stream: MediaStream) => void {
  const followed = new WeakSet<MediaStream>();
  return (stream) => {
    if (!followed.has(stream)) {
      followed.add(stream);
      for (const type of ["addtrack", "removetrack"]) stream.addEventListener(type, () => onChange(stream));
    }
    onChange(stream);
  };
}

/** The player's end of the call with one phone: it answers the phone's offers and watches that its media keeps moving.
 * `send` takes what is for that phone. */
export function createPlayerCall({
  RTC,
  now,
  send,
  onStream,
  onConnected,
  onHealth,
  onRecordingRequest,
}: {
  RTC: typeof RTCPeerConnection;
  now: () => number;
  send: (message: object) => void;
  onStream: (stream: MediaStream) => void;
  onConnected: () => void;
  onHealth?: (health: LinkHealth) => void;
  onRecordingRequest?: (request: RecordingRequest) => void;
}): { message(message: SignalMessage): Promise<void>; peer(state: PeerState): void; networkDelay(): Promise<number>; close(): void } {
  let pc: RTCPeerConnection | null = null;
  const watch = createStallWatch(now);
  let incoming: MediaStream | null = null; // what the call carries: the media expected to be moving
  let watching: ReturnType<typeof setTimeout> | undefined;
  let lost = false; // a connected phone has left the room: say when it is back
  let live = false; // the call has connected
  /** Look at the call's counters, and again in a while: a stall asks the phone for a new call. */
  const check = async (): Promise<void> => {
    const peer = pc;
    if (!peer || (!live && !watch.stalled)) return;
    const counters = await callCounters(peer, incoming, "inbound");
    if (peer !== pc) return; // replaced while we looked
    const event = watch.sample(counters);
    if (event === "stall") onHealth?.("reconnecting");
    if (event === "stall" || event === "retry") send({ type: "stall" });
    if (event === "recovered") {
      onHealth?.("back");
      send({ type: "recovered" });
    }
  };
  const keepChecking = (): void => {
    clearTimeout(watching);
    watching = setTimeout(() => void check().finally(() => pc && keepChecking()), CHECK_MS);
    background(watching);
  };
  const closePc = () => {
    clearTimeout(watching);
    watch.restart();
    live = false;
    incoming = null;
    pc?.close();
    pc = null;
  };
  /** The player's end of a new connection: its tracks go to `onStream`, "connected" to `onConnected`. */
  const startPeer = (): RTCPeerConnection => {
    const peer = new RTC(RTC_CONFIG);
    peer.ontrack = ({ streams }) => {
      const stream = streams[0];
      if (!stream) return;
      incoming = stream;
      onStream(stream);
    };
    wirePeer(peer, { send }, () => {
      live = true;
      if (lost) onHealth?.("back");
      lost = false;
      onConnected();
    });
    keepChecking();
    return peer;
  };
  return {
    async message(message) {
      if (message.type === "offer") {
        if (message.fresh) {
          // a new call in place of a working one: the phone saw its media stop before the player did
          if (live && !watch.stalled) {
            lost = true;
            onHealth?.("reconnecting");
          }
          closePc();
        }
        // the first offer starts the connection; later ones (the camera switched on or off) renegotiate it
        pc ??= startPeer();
        await pc.setRemoteDescription(message.description);
        await pc.setLocalDescription(await pc.createAnswer());
        send({ type: "answer", description: pc.localDescription });
      } else if (message.type === "candidate" && pc) {
        await pc.addIceCandidate(message.candidate);
      } else if (message.type === "record" && typeof message.on === "boolean" && typeof message.overlay === "boolean") {
        onRecordingRequest?.({ on: message.on, overlay: message.overlay });
      }
    },
    peer(state) {
      if (state === "left" && live) {
        lost = true;
        onHealth?.("reconnecting");
      }
      closePc(); // a phone that left, or came back (a reloaded page), is a new connection
    },
    async networkDelay() {
      return pc ? delayFromStats([...(await pc.getStats()).values()] as StatsReport[]) : 0;
    },
    close: closePc,
  };
}

/**
 * Player side. Opens a room (or joins `room`, one opened earlier) and resolves to `{ joinUrl, qrSvg, stop, networkDelay }` at once; `onStream(stream)` runs
 * when a phone's media arrives (again after a reconnect), `onState("waiting"|"connected"|"left")` as it changes.
 */
/** The player's socket address for this room; `releasing` asks the server to let the room's phones go. */
export function playerSocketUrl(origin: string, { room, playerToken }: PhoneRoom, releasing: boolean, seats?: number): string {
  const url = new URL(roomSocketUrl(origin, room, "player", playerToken));
  if (releasing) url.searchParams.set("release", "1");
  if (seats !== undefined) url.searchParams.set("seats", String(seats));
  return url.toString();
}

export async function openPhoneLink({
  onStream,
  onState,
  onRecordingRequest,
  onClosed,
  room: given,
  release = false,
  onHealth,
  now = () => performance.now(),
  fetchImpl = fetch,
  origin = location.origin,
  ...impls
}: {
  onStream: (stream: MediaStream) => void;
  onState: (state: LinkState) => void;
  onRecordingRequest?: (request: RecordingRequest) => void;
  /** The server closed the player's socket, with this code (CLOSE_NO_ROOM: the room has ended). */
  onClosed?: (code: number) => void;
  /** A room to join (the night's) rather than open a new one. */
  room?: PhoneRoom;
  /** A new singer's turn: the server closes the room's phone (the last singer's) so another can scan in. */
  release?: boolean;
  /** The phone's media stopped ("reconnecting") or is moving again ("back"). */
  onHealth?: (health: LinkHealth) => void;
  now?: () => number;
  fetchImpl?: typeof fetch;
  origin?: string;
} & Impls): Promise<PhoneLink> {
  const phoneRoom = given ?? (await openRoom(fetchImpl));
  const { joinUrl, qrSvg } = phoneRoom;
  const call = createPlayerCall({
    RTC: impls.RTCPeerConnectionImpl ?? RTCPeerConnection,
    now,
    send: (message) => socket.send(message),
    onStream,
    onConnected: () => onState("connected"),
    ...(onHealth ? { onHealth } : {}),
    ...(onRecordingRequest ? { onRecordingRequest } : {}),
  });
  let stopped = false;
  const backoff = createBackoff();
  /** The player's socket; a dropped one is opened again after a wait (without releasing the phone a second time). */
  const connect = (releasing: boolean) => {
    return openSocket(playerSocketUrl(origin, phoneRoom, releasing, 1), { // one call here, so one phone
      WebSocketImpl: impls.WebSocketImpl,
      onClose: (code) => {
        onClosed?.(code);
        if (stopped) return;
        call.close(); // the server forgets this player: the phone offers anew when it joins again
        if (FINAL_CLOSES.has(code)) return;
        backoff.later(() => (socket = connect(false)));
      },
      onPeer: (state) => {
        backoff.worked();
        call.peer(state);
        onState(state === "left" ? "left" : "waiting");
      },
      onMessage: call.message,
    });
  };
  let socket = connect(release);
  onState("waiting");
  return {
    room: phoneRoom,
    joinUrl,
    qrSvg,
    networkDelay: call.networkDelay,
    recordingState: (state) => socket.send({ type: "record-state", state }),
    stop() {
      stopped = true;
      backoff.cancel();
      call.close();
      socket.close();
    },
  };
}

/**
 * Phone side (call from a tap, for the permission prompts). Sends the microphone to the player; the camera starts off and
 * `setCamera` turns it on and off, while the microphone stays connected.
 * Resolves to `{ stream, setCamera, stop }`; `onState("waiting"|"connected"|"left"|"closed")` as it changes. It offers
 * anew whenever the player (re)joins, so either side can reload.
 */
export async function joinAsPhone({
  room,
  token,
  onState,
  onRecording,
  origin = location.origin,
  mediaDevices = navigator.mediaDevices,
  storage = pageStorage("sessionStorage"), // blocked: the phone still joins, it just cannot resume
  rejoin,
  now = () => performance.now(),
  ...impls
}: {
  room: string;
  token: string;
  storage?: ResumeStorage | null;
  /** The seat kept for later, so the phone can come back without scanning again. */
  rejoin?: RejoinStore;
  now?: () => number;
  onState: (state: PhoneState) => void;
  onRecording?: (state: RecordingState) => void;
  origin?: string;
  mediaDevices?: MediaDevices;
} & Impls): Promise<PhoneSession> {
  let chosen: string | null = null; // the mic the singer is on, once they have switched
  const microphone = () => mediaDevices.getUserMedia({
    audio: chosen === null ? RAW_AUDIO : { ...RAW_AUDIO, deviceId: { ideal: chosen } }, // gone: any mic is better than none
    video: false,
  });
  const stream = await microphone();
  const RTC = impls.RTCPeerConnectionImpl ?? RTCPeerConnection;
  let pc: RTCPeerConnection | null = null;
  let camera: MediaStreamTrack | null = null;
  let cameraSender: RTCRtpSender | null = null;
  let micSender: RTCRtpSender | null = null;
  let cameraFacing: CameraFacing = "user";
  const watch = createStallWatch(now);
  let live = false; // the call has connected
  let offered = 0; // when the current call was offered
  let calls = 0; // counts the offers made: an older one that is still waiting for a device gives up
  const sendOffer = async (peer: RTCPeerConnection): Promise<void> => {
    await peer.setLocalDescription(await peer.createOffer());
    socket.send({ type: "offer", description: peer.localDescription, ...(peer === unoffered ? { fresh: true } : {}) });
    if (peer === unoffered) unoffered = null;
  };
  let unoffered: RTCPeerConnection | null = null; // a new connection whose first offer is still to go
  const cameraRequest = (facing: CameraFacing): MediaStreamConstraints => ({ audio: false, video: { facingMode: { ideal: facing }, width: { ideal: 640 } } });
  const anyEnded = (): boolean => stream.getTracks().some((track) => track.readyState === "ended");
  /** A phone's browser may end the tracks of a page in the background: take them again. */
  const revive = async (): Promise<void> => {
    for (const old of stream.getTracks().filter((track) => track.readyState === "ended")) {
      const track = (await (old === camera ? mediaDevices.getUserMedia(cameraRequest(cameraFacing)) : microphone())).getTracks()[0];
      if (!track) continue;
      stream.removeTrack(old);
      stream.addTrack(track);
      if (old === camera) camera = track;
    }
  };
  const offer = async (): Promise<void> => {
    const mine = ++calls;
    offered = now();
    live = false;
    watch.restart();
    if (anyEnded()) {
      await revive();
      if (mine !== calls || stopped) return;
    }
    pc?.close();
    const peer = new RTC(RTC_CONFIG);
    pc = peer;
    cameraSender = null;
    stream.getTracks().forEach((track) => {
      const sender = peer.addTrack(track, stream);
      if (track === camera) cameraSender = sender;
      if (track.kind === "audio") micSender = sender;
    });
    wirePeer(peer, { send: (message) => socket.send(message) }, (state) => {
      live = true;
      onState(state);
    });
    unoffered = peer;
    await sendOffer(peer);
  };
  /** The media has stopped: say so and start a new call. */
  const callAgain = (): void => {
    onState("reconnecting");
    void offer();
  };
  /** Stop the camera and take it out of the stream and the connection; whether there was one. */
  const dropCamera = (): boolean => {
    if (!camera) return false;
    camera.stop();
    stream.removeTrack(camera);
    if (pc && cameraSender) pc.removeTrack(cameraSender);
    camera = null;
    cameraSender = null;
    return true;
  };
  /** A new track the singer asked for, from the microphone or the camera; `missing` says what there is none of. */
  const capture = async (constraints: MediaStreamConstraints, missing: "No microphone" | "No camera"): Promise<MediaStreamTrack> => {
    const media = await mediaDevices.getUserMedia(constraints);
    const track = constraints.audio ? media.getAudioTracks()[0] : media.getVideoTracks()[0];
    if (!track) throw new Error(missing);
    return track;
  };
  const resume = resumeSecret(storage, room);
  const seat = rejoin?.load();
  const keptSecret = seat?.room === room ? seat.secret : undefined; // a new tab has no secret of its own
  let stopped = false;
  const backoff = createBackoff();
  /** The room's socket; a dropped one is opened again after a wait, showing the resume secret. */
  const connect = () => openSocket(roomSocketUrl(origin, room, "phone", token, resume.value ?? keptSecret), {
    WebSocketImpl: impls.WebSocketImpl,
    onResume: (secret) => {
      resume.keep(secret);
      rejoin?.save({ room, token, secret });
      backoff.worked(); // this join worked
    },
    onPeer: (state) => {
      if (state === "left") live = false;
      onRecording?.("off"); // a player that comes or goes knows nothing of an earlier say-so: every performance starts unrecorded
      if (state === "joined") void offer();
      else onState("left");
    },
    onMessage: async (message) => {
      if (message.type === "stall" && pc && now() - offered >= STALL_MS) callAgain(); // not while a new call is on its way
      else if (message.type === "recovered") onState("connected");
      else if (message.type === "answer" && pc) await pc.setRemoteDescription(message.description);
      else if (message.type === "candidate" && pc) await pc.addIceCandidate(message.candidate);
      else if (message.type === "record-state" && RECORDING_STATES.includes(message.state)) onRecording?.(message.state);
    },
    onClose: (code) => {
      if (code in CLOSE_STATES) rejoin?.forget(); // the room is gone, or the seat is no longer this phone's
      if (stopped || FINAL_CLOSES.has(code)) {
        endCall(); // this phone is out of the room: nothing more to send, and nothing to watch
        return onState(CLOSE_STATES[code] ?? "closed");
      }
      onState("reconnecting");
      backoff.later(() => (socket = connect()));
    },
  });
  /** Close the call and stop watching it. */
  const endCall = (): void => {
    clearInterval(watching);
    pc?.close();
    pc = null;
  };
  let socket = connect();
  /** In the background a page's timers crawl and its media may stop: it is judged again once it is in front. */
  const hidden = (): boolean => typeof document !== "undefined" && document.visibilityState === "hidden";
  const check = async (): Promise<void> => {
    const peer = pc;
    if (hidden()) return watch.restart();
    if (!peer || (!live && !watch.stalled)) return;
    const counters = await callCounters(peer, stream, "outbound");
    if (peer !== pc || stopped) return; // replaced while we looked
    const failed = peer.connectionState === "failed" || peer.connectionState === "disconnected";
    const event = watch.sample(failed ? { call: 0 } : counters);
    if (event === "stall") callAgain();
    else if (event === "retry") socket.close(); // a new call did not help: join the room again, with the same seat
    else if (event === "recovered") onState("connected");
  };
  const watching = setInterval(() => void check(), CHECK_MS);
  background(watching);
  const shown = (): void => {
    if (hidden()) return;
    watch.restart();
    if (anyEnded()) callAgain();
  };
  if (typeof document !== "undefined") document.addEventListener("visibilitychange", shown);
  onState("waiting");
  return {
    stream,
    async setMicrophone(deviceId) {
      const track = await capture({ audio: { ...RAW_AUDIO, deviceId: { exact: deviceId } }, video: false }, "No microphone");
      if (stopped) return track.stop();
      chosen = deviceId;
      const old = stream.getAudioTracks();
      stream.addTrack(track);
      old.forEach((previous) => stream.removeTrack(previous));
      await micSender?.replaceTrack(track);
      old.forEach((previous) => previous.stop());
    },
    async setCamera(on, facing = "user") {
      cameraFacing = facing;
      if (!on) {
        if (dropCamera() && pc) await sendOffer(pc);
        return;
      }
      const track = await capture(cameraRequest(facing), "No camera");
      dropCamera();
      stream.addTrack(track);
      camera = track;
      if (pc) {
        cameraSender = pc.addTrack(track, stream);
        await sendOffer(pc);
      }
    },
    setRecording(on, overlay = false) {
      socket.send({ type: "record", on, overlay: on && overlay });
    },
    setJoin(how) {
      socket.send({ type: "seat", join: how });
    },
    stop() {
      stopped = true;
      rejoin?.touch();
      backoff.cancel();
      if (typeof document !== "undefined") document.removeEventListener("visibilitychange", shown);
      endCall();
      socket.close();
      stream.getTracks().forEach((track) => track.stop());
    },
  };
}

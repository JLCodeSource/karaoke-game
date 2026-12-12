// The night's room as the playing page and the TV see it: a seat for each phone, and which of them are singing.
// The server's side of the messages is karaoke_app/phone_routes.py (docs/api.md).

import {
  createBackoff, createPlayerCall, FINAL_CLOSES, followTracks, openRoom, openSocket, playerSocketUrl, type Join, type PhoneRoom, type RecordingRequest, type RecordingState, type SeatInfo, type SignalMessage,
} from "./phone.js";
import { sameName } from "./names.js";

/** How many sing at once: the server lets no more than this many phones have their mic on. */
export const MAX_SINGERS = 2;

/** One phone in the room. */
export interface Seat {
  id: string;
  /** The signed-in singer's name, else what the phone calls itself ("" when it says nothing). */
  name: string;
  account: boolean;
  mic: boolean;
  video: boolean;
  /** How it joined a turn already playing: as a duet voice, to compete, or ("") not at all. */
  join: Join;
  /** Its sound only: safe to record and score. */
  audio: MediaStream | null;
  /** Its picture only. */
  camera: MediaStream | null;
}

export type SeatEvent =
  | { type: "seat-joined" | "seat-changed" | "seat-left" | "seat-connected"; seat: Seat }
  | { type: "seat-health"; seat: Seat; health: "reconnecting" | "back" };

export interface RoomClient {
  /** The room's join link and QR code. */
  room: PhoneRoom;
  /** The phones in the room, in the order they joined. */
  seats(): readonly Seat[];
  subscribe(listener: (event: SeatEvent) => void): () => void;
  /** One-way delay of a phone's media, in seconds. */
  networkDelay(seatId: string): Promise<number>;
  onRecordingRequest(listener: (seatId: string, request: RecordingRequest) => void): void;
  recordingState(seatId: string, state: RecordingState): void;
  /** A new singer: join the room again telling the server to let the phones in it go, so another can scan in. */
  release(): void;
  stop(): void;
}

/**
 * Which seat sings each of a turn's singers (at most `MAX_SINGERS`): the one under the singer's name, ignoring case,
 * else the next seat that is nobody else's, null when there is none. A turn open to anyone takes the first seats. Only
 * a seat with its mic on sings.
 */
export function singerSeats(seats: readonly Seat[], singers: readonly string[]): (Seat | null)[] {
  const mics = seats.filter((seat) => seat.mic);
  if (!singers.length) return mics.slice(0, MAX_SINGERS);
  const named = singers.slice(0, MAX_SINGERS).map((name) => mics.find((seat) => sameName(seat.name, name)) ?? null);
  const others = mics.filter((seat) => !named.includes(seat));
  return named.map((seat) => seat ?? others.shift() ?? null);
}

export interface RoomClientOptions {
  /** A room to join (the night's) rather than open a new one. */
  room?: PhoneRoom;
  /** The server closed the player's socket, with this code. */
  onClosed?: (code: number) => void;
  /** A stream of just these tracks (default `new MediaStream(tracks)`). */
  makeStream?: (tracks: MediaStreamTrack[]) => MediaStream;
  now?: () => number;
  fetchImpl?: typeof fetch;
  origin?: string;
  RTCPeerConnectionImpl?: typeof RTCPeerConnection;
  WebSocketImpl?: typeof WebSocket | undefined;
}

/** What a seat's phone says, as the player hears it. */
type FromSeat = (SignalMessage & { seat: string }) | { type: "seat"; seat: SeatInfo };

/** A seat and the call with its phone. */
interface Member {
  seat: Seat;
  call: ReturnType<typeof createPlayerCall>;
}

/** `current` if it holds exactly these tracks, else a new stream of them (null for none). */
function streamFor(current: MediaStream | null, tracks: MediaStreamTrack[], make: (tracks: MediaStreamTrack[]) => MediaStream): MediaStream | null {
  const held = current?.getTracks() ?? [];
  if (held.length === tracks.length && tracks.every((track) => held.includes(track))) return current;
  return tracks.length ? make(tracks) : null;
}

/** The player's end of a room: opens it (or joins `room`) and keeps a call with each phone. */
export async function openRoomClient({
  room: given,
  onClosed,
  makeStream = (tracks) => new MediaStream(tracks),
  now = () => performance.now(),
  fetchImpl = fetch,
  origin = location.origin,
  RTCPeerConnectionImpl,
  WebSocketImpl,
}: RoomClientOptions = {}): Promise<RoomClient> {
  const room = given ?? (await openRoom(fetchImpl));
  const members = new Map<string, Member>();
  const listeners = new Set<(event: SeatEvent) => void>();
  let recordingRequested: (seatId: string, request: RecordingRequest) => void = () => {};
  const tell = (event: SeatEvent): void => listeners.forEach((listener) => listener(event));
  const changed = (seat: Seat): void => tell({ type: "seat-changed", seat });
  const send = (id: string, message: object): void => socket.send({ ...message, seat: id });

  /** The seat's sound and picture, apart, from what its call carries now. */
  const take = (seat: Seat, media: MediaStream): void => {
    const audio = streamFor(seat.audio, media.getAudioTracks(), makeStream);
    const camera = streamFor(seat.camera, media.getVideoTracks(), makeStream);
    if (audio === seat.audio && camera === seat.camera) return;
    seat.audio = audio;
    seat.camera = camera;
    changed(seat);
  };
  const sit = (info: SeatInfo): Member => {
    const seat: Seat = { ...info, audio: null, camera: null };
    const call = createPlayerCall({
      RTC: RTCPeerConnectionImpl ?? RTCPeerConnection,
      now,
      send: (message) => send(seat.id, message),
      onStream: followTracks((media) => take(seat, media)),
      onConnected: () => tell({ type: "seat-connected", seat }),
      onHealth: (health) => tell({ type: "seat-health", seat, health }),
      onRecordingRequest: (request) => recordingRequested(seat.id, request),
    });
    const member = { seat, call };
    members.set(seat.id, member);
    tell({ type: "seat-joined", seat });
    return member;
  };
  const leave = (id: string): void => {
    const member = members.get(id);
    if (!member) return;
    member.call.close();
    members.delete(id);
    tell({ type: "seat-left", seat: member.seat });
  };
  const empty = (): void => [...members.keys()].forEach(leave);

  let stopped = false;
  const backoff = createBackoff();
  /** The player's socket; a dropped one is opened again after a wait, and the server then says who is there. */
  const connect = (releasing = false) => {
    const opened: ReturnType<typeof openSocket> = openSocket(playerSocketUrl(origin, room, releasing), {
      WebSocketImpl,
      onClose: (code) => {
        if (socket !== opened) return; // replaced by release()
        onClosed?.(code);
        if (stopped) return;
        empty(); // the phones offer anew when this player joins again
        if (!FINAL_CLOSES.has(code)) backoff.later(() => (socket = connect()));
      },
      onPeer: (state, info) => {
        backoff.worked();
        if (!info) return;
        if (state === "left") return leave(info.id);
        const member = members.get(info.id);
        if (member) member.call.peer(state); // the phone's page was loaded again: a new call
        else sit(info);
      },
      onMessage: async (incoming) => {
        const message = incoming as unknown as FromSeat;
        if (message.type === "seat") {
          const member = members.get(message.seat.id);
          if (!member) return;
          Object.assign(member.seat, message.seat);
          changed(member.seat);
        } else {
          await members.get(message.seat)?.call.message(message);
        }
      },
    });
    return opened;
  };
  let socket = connect();

  return {
    room,
    seats: () => [...members.values()].map((member) => member.seat),
    subscribe(listener) {
      listeners.add(listener);
      return () => void listeners.delete(listener);
    },
    networkDelay: async (seatId) => members.get(seatId)?.call.networkDelay() ?? 0,
    onRecordingRequest: (listener) => (recordingRequested = listener),
    recordingState: (seatId, state) => send(seatId, { type: "record-state", state }),
    release() {
      const last = socket;
      backoff.cancel();
      empty();
      socket = connect(true);
      last.close();
    },
    stop() {
      stopped = true;
      backoff.cancel();
      members.forEach((member) => member.call.close());
      socket.close();
    },
  };
}

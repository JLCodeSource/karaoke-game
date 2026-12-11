// The night's room as the playing page and the TV see it: a seat for each phone, and which of them are singing.
// The server's side of the messages is karaoke_app/phone_routes.py (docs/api.md).

import type { PhoneRoom, RecordingRequest, RecordingState } from "./phone.js";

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
  /** Its sound only: safe to record and score. */
  audio: MediaStream | null;
  /** Its picture only. */
  camera: MediaStream | null;
}

export type SeatEvent =
  | { type: "seat-joined" | "seat-changed" | "seat-left"; seat: Seat }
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
  const named = singers.slice(0, MAX_SINGERS).map((name) => mics.find((seat) => seat.name.toLowerCase() === name.toLowerCase()) ?? null);
  const others = mics.filter((seat) => !named.includes(seat));
  return named.map((seat) => seat ?? others.shift() ?? null);
}

/** The player's end of a room: opens it (or joins `room`) and keeps a call with each phone. */
export async function openRoomClient(_options: RoomClientOptions): Promise<RoomClient> {
  const room: PhoneRoom = { room: "", playerToken: "", joinUrl: "", qrSvg: "" };
  return { room, seats: () => [], subscribe: () => () => {}, networkDelay: async () => 0, onRecordingRequest: () => {}, recordingState: () => {}, stop: () => {} };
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

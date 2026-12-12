// The TV page (tv.html) runs the existing player (player.html?tv=1) in a frame and hears from it here: the player
// reports its live score and when the song has ended, as window messages to the page that frames it.

import type { SecondResult } from "./performances.js";
import type { LinkRequest } from "./tv-room.js";
import type { PhoneLink } from "./phone.js";
import type { ControlMessage } from "./controls.js";
import type { LinkHealth, PhoneRoom, RecordingRequest, RecordingState } from "./phone.js";
import { turnUrl, type Turn } from "./queue.js";

export const REPORT_SOURCE = "karaoke-player";

/** What the player tells the TV page. */
export interface PlayerReport {
  source: typeof REPORT_SOURCE;
  type: "score" | "ended";
  score: number;
  /** With "ended": what to keep of the result (none when nothing was sung). */
  details?: object;
  /** With "ended" in a duet: the second singer's own result. */
  second?: SecondResult;
}

/** Where reports go: a window (the frame's parent). */
export interface MessageTarget {
  postMessage(message: unknown, targetOrigin: string): void;
}

export interface Reporter {
  score(value: number): void;
  ended(value: number, details?: object | null, second?: SecondResult | null): void;
}

/** The player's side: sends reports to `target`, or nowhere when the player is not on a TV. */
export function createReporter(target: MessageTarget | null, origin: string): Reporter {
  let lastScore: number | null = null;
  const send = (type: PlayerReport["type"], score: number, details?: object | null, second?: SecondResult | null): void => {
    const report: PlayerReport = { source: REPORT_SOURCE, type, score, ...(details ? { details } : {}), ...(second ? { second } : {}) };
    target?.postMessage(report, origin);
  };
  return {
    score(value) {
      if (value === lastScore) return; // the roll redraws every frame: tell the TV only when the score moves
      lastScore = value;
      send("score", value);
    },
    ended: (value, details, second) => send("ended", value, details, second),
  };
}

const isRecord = (value: unknown): value is object => typeof value === "object" && value !== null && !Array.isArray(value);

/** A second singer's result from a message, or null when any of it is missing. */
function secondResult(data: unknown): SecondResult | null {
  if (!isRecord(data)) return null;
  const { name, score, details } = data as Record<string, unknown>;
  return typeof name === "string" && name !== "" && typeof score === "number" && Number.isFinite(score) && isRecord(details) ? { name, score, details } : null;
}

/** The TV page's side: a report from a message's data, or null for anything else. */
export function parseReport(data: unknown): PlayerReport | null {
  if (!isRecord(data)) return null;
  const { source, type, score, details, second } = data as Record<string, unknown>;
  if (source !== REPORT_SOURCE || (type !== "score" && type !== "ended")) return null;
  if (typeof score !== "number" || !Number.isFinite(score)) return null;
  const other = secondResult(second);
  return { source, type, score, ...(isRecord(details) ? { details } : {}), ...(other ? { second: other } : {}) };
}

/** The query of the player for a turn on the TV: the turn's own link, in TV mode. */
export function tvPlayerSearch(turn: Pick<Turn, "song_id" | "singers">, { debug = null, fakemic = false }: { debug?: string | null; fakemic?: boolean } = {}): string {
  const params = new URLSearchParams(turnUrl(turn, debug));
  params.set("tv", "1");
  if (fakemic) params.set("fakemic", "1");
  return `?${params}`;
}

/** Put `value` on `target` (a window) under `name`, for the other page (TV or player, same origin) to call. */
function offer(target: object, name: string, value: unknown): void {
  (target as Record<string, unknown>)[name] = value;
}

/** Call what the player in `frame` offered under `name`; `fallback` when it offers nothing, or is not a player of ours,
 * or fails. */
function ask<A extends unknown[], R>(frame: object | null, name: string, fallback: R, ...args: A): R {
  try {
    return (frame as Record<string, ((...a: A) => R) | undefined> | null)?.[name]?.(...args) ?? fallback;
  } catch {
    return fallback;
  }
}

/** The TV page that frames a TV player (`?tv=1`), or null for any other player: where the player's hooks reach. */
function tvParent(search: string, parent: object | null): object | null {
  return new URLSearchParams(search).has("tv") ? parent : null;
}

/** What the TV page offers the player in its frame: somewhere to put the singer's video. */
export interface VideoSink {
  show(stream: MediaStream | null): void;
  /** The singer asks for the performance to be recorded (or not); where it stands after that. */
  record?(request: RecordingRequest): Promise<RecordingState>;
}

export const VIDEO_SINK = "karaokeTvVideo";

export function installVideoSink(target: object, sink: VideoSink): void {
  offer(target, VIDEO_SINK, sink);
}

/**
 * The player's way to the TV page: a function that publishes a stream (null: none) to the page that frames it, only when
 * this is a TV player (`?tv=1`) in a frame. A MediaStream cannot be posted, so the page offers its sink on its window and
 * the (same-origin) player calls it. A page without a sink, or one that refuses, never reaches the song.
 */
export function tvVideoPublisher(search: string, parent: object | null): ((stream: MediaStream | null) => void) | undefined {
  const tv = tvParent(search, parent);
  if (tv === null) return undefined;
  return (stream) => {
    try {
      (tv as { [VIDEO_SINK]?: VideoSink })[VIDEO_SINK]?.show(stream);
    } catch {
      /* the TV page is not there, or not ours: the singer is heard all the same */
    }
  };
}

/** What the player offers the TV page for the performance video: the song's sound, and its lyrics and score as a canvas. */
export const BACKING_HOOK = "karaokeBacking";

/** The player's side: lets the TV page ask for the song's sound (a stream), given the player's mixer (once it exists). */
export function installBackingHook(target: object, mixer: () => { tap?(): MediaStream | null } | null): void {
  offer(target, BACKING_HOOK, (): MediaStream | null => mixer()?.tap?.() ?? null);
}

/** The TV page's side: the song's sound from the player in `frame`, or null when it cannot be had. */
export function backingOf(frame: object | null): MediaStream | null {
  return ask<[], MediaStream | null>(frame, BACKING_HOOK, null); // null: the video is made without the backing
}

/**
 * The player's way to ask the TV page to record: a function (only for a TV player in a frame, like `tvVideoPublisher`)
 * that answers where recording stands. A TV page that cannot, or fails, answers "off": nothing is being recorded.
 */
export function tvRecordingRequester(search: string, parent: object | null): ((request: RecordingRequest) => Promise<RecordingState>) | undefined {
  const tv = tvParent(search, parent);
  if (tv === null) return undefined;
  return async (request) => {
    try {
      return (await (tv as { [VIDEO_SINK]?: VideoSink })[VIDEO_SINK]?.record?.(request)) ?? "off";
    } catch {
      return "off"; // the TV page is not there, or not ours, or it failed: nothing is being recorded
    }
  };
}

/** What the player offers the TV page for telling the phone where recording stands (the TV keeper's state changes). */
export const RECORDING_STATE_HOOK = "karaokeRecordingState";

export function installRecordingStateHook(target: object, send: (state: RecordingState) => void): void {
  offer(target, RECORDING_STATE_HOOK, send);
}

/** The TV page's side: tell the player in `frame` where recording stands, for it to pass on to the phone. */
export function pushRecordingState(frame: object | null, state: RecordingState): void {
  ask(frame, RECORDING_STATE_HOOK, undefined, state); // a gone player: the phone keeps showing what it last knew
}

/** What the TV page offers the player in its frame: the night's phone room, so every turn's player joins the same one. */
export interface RoomKeeper {
  get(): PhoneRoom | null;
  set(room: PhoneRoom | null): void;
  handover(): boolean;
  /** Whether the TV wants a mic code on show (`fresh`: a new one; said once, to the player that asks first). */
  code(): MicCode;
  /** The player in the frame hears the TV page's later say on the mic code. */
  onCode(listen: (code: MicCode) => void): void;
  /** A phone joined (or left) this player as a mic. */
  joined(on: boolean): void;
  /** The phone's media stopped, or is moving again. */
  health(health: LinkHealth): void;
  /** A link to the room through the TV page, which holds the call with the phone (tv-room.ts). */
  link?: (request: LinkRequest) => Promise<PhoneLink>;
}

/** The TV page's say on the mic code: shown or hidden, and whether a shown one must be a new one. */
export interface MicCode {
  show: boolean;
  fresh: boolean;
}

const PHONE_ROOM = "karaokeTvPhoneRoom";

/** The TV page's own hold on the keeper: it says who sings each turn. */
export interface NightRooms {
  turn(singers: readonly string[] | null | undefined): void;
  /** Note the singers of the turn about to start; true when the room should be freed of the last one's phones. */
  next(singers: readonly string[] | null | undefined): boolean;
  /** Show the mic code on the player (`fresh`: a new one), or hide it. */
  code(show: boolean, fresh: boolean): void;
  /** Hear that a phone joined (or left) the player as a mic. */
  onJoined(listen: (on: boolean) => void): void;
  /** Hear that the phone's media stopped, or is moving again. */
  onHealth(listen: (health: LinkHealth) => void): void;
}

/**
 * The TV page's side: keep the night's phone room on `target` (its window) for every turn's player. When a turn's singers
 * are not the last turn's, its player is told once (`handover()`) to release the last singer's phone.
 */
export function installRoomKeeper(target: object, link?: RoomKeeper["link"]): NightRooms {
  let kept: PhoneRoom | null = null;
  let singers: string | null = null;
  let handover = false;
  let asked: MicCode = { show: false, fresh: false }; // what the TV page last said about the mic code
  let listen: ((code: MicCode) => void) | null = null; // the player in the frame, hearing it as it changes
  let joined: (on: boolean) => void = () => {};
  let health: (health: LinkHealth) => void = () => {};
  const keeper: RoomKeeper = {
    get: () => kept,
    set(room) {
      kept = room;
    },
    handover() {
      const now = handover;
      handover = false;
      return now;
    },
    code() {
      const now = asked;
      asked = { ...asked, fresh: false }; // a new code is asked of one player once
      return now;
    },
    onCode(next) {
      listen = next;
    },
    joined: (on) => joined(on),
    health: (now) => health(now),
    ...(link ? { link } : {}),
  };
  offer(target, PHONE_ROOM, keeper);
  return {
    code(show, fresh) {
      asked = { show, fresh };
      try {
        listen?.(keeper.code());
      } catch {
        listen = null; // that player's page is gone: the next one asks for the code when it starts
      }
    },
    onJoined(next) {
      joined = next;
    },
    onHealth(next) {
      health = next;
    },
    next(names) {
      const key = JSON.stringify(names ?? []);
      const changed = singers !== null && key !== singers;
      singers = key;
      handover = false;
      return changed;
    },
    turn(names) {
      const changed = this.next(names);
      handover = changed;
    },
  };
}

/**
 * The player's way to the TV page's room keeper: only for a TV player (`?tv=1`) in a frame, like `tvVideoPublisher`.
 * A page without one keeps nothing: each player then opens its own room, as a player outside the TV does.
 */
export function tvRoomKeeper(search: string, parent: object | null): RoomKeeper | undefined {
  const tv = tvParent(search, parent);
  if (tv === null) return undefined;
  const keeper = (): RoomKeeper | undefined => (tv as { [PHONE_ROOM]?: RoomKeeper })[PHONE_ROOM];
  return {
    get: () => keeper()?.get() ?? null,
    set: (room) => keeper()?.set(room),
    handover: () => keeper()?.handover() ?? false,
    code: () => keeper()?.code?.() ?? { show: false, fresh: false },
    onCode: (listen) => keeper()?.onCode?.(listen),
    joined: (on) => keeper()?.joined?.(on),
    health: (now) => keeper()?.health?.(now),
    ...(keeper()?.link ? { link: (request: LinkRequest) => keeper()!.link!(request) } : {}),
  };
}

/** What the TV page uses to work the player in its frame (controls.ts). */
export const CONTROL_HOOK = "karaokeControl";

/** The player's side: takes the TV page's controls; `apply` says whether one changed anything. */
export function installControlHook(target: object, apply: (message: ControlMessage) => boolean): void {
  offer(target, CONTROL_HOOK, apply);
}

/** The TV page's side: give the player in `frame` a control; false when it took none. */
export function pushControl(frame: object | null, message: ControlMessage): boolean {
  return ask(frame, CONTROL_HOOK, false, message);
}

/** What the TV page tells the player in its frame when another phone takes the turn over. */
export const NEW_SINGER_HOOK = "karaokeNewSinger";

/** The player's side: `start` runs when the turn's singer is replaced mid-song. */
export function installNewSingerHook(target: object, start: (name: string) => void): void {
  offer(target, NEW_SINGER_HOOK, (name: string): boolean => {
    start(name);
    return true;
  });
}

/** The TV page's side: tell the player in `frame` who sings now; false when it is not a player of ours. */
export function pushNewSinger(frame: object | null, name: string): boolean {
  return ask(frame, NEW_SINGER_HOOK, false, name);
}

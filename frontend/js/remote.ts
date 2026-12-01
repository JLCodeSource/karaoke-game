// The phone remote for karaoke night (remote.html): what it shows of the queue, and what its buttons do. The page
// (remote-page.ts) draws; this decides. Only the existing queue API is used.

import type { SongSummary } from "./library.js";
import type { QueueClient, Turn } from "./queue.js";

/** How many songs the search lists at most (a phone screen is small). */
export const RESULT_LIMIT = 30;
/** How long a first tap on Skip waits for the second. */
export const CONFIRM_MS = 3000;

export interface WaitingRow {
  turn: Turn;
  canUp: boolean;
  canDown: boolean;
}

export interface NextButton {
  text: string;
  disabled: boolean;
}

export interface RemoteView {
  now: Turn | null;
  waiting: WaitingRow[];
  next: NextButton;
}

/** One song in the search results. */
export interface SongChoice {
  song_id: string;
  label: string;
  playable: boolean;
  badges: string[];
}

export interface RemoteScreen {
  show(view: RemoteView): void;
  results(songs: SongChoice[]): void;
  /** Good news for the person holding the phone (null clears it). */
  notice(text: string | null): void;
  problem(text: string | null): void;
  /** Skip has been tapped once: the next tap really skips. */
  confirming(on: boolean): void;
}

export interface Remote {
  refresh(): Promise<void>;
  start(): () => void;
  search(text: string): Promise<void>;
  add(song: SongChoice, singersText: string, fair: boolean): Promise<void>;
  skip(): Promise<void>;
  move(entryId: string, by: -1 | 1): Promise<void>;
  remove(entryId: string): Promise<void>;
}

export interface RemoteOptions {
  queue: QueueClient;
  screen: RemoteScreen;
  listSongs: (params: URLSearchParams) => Promise<SongSummary[]>;
  setTimer?: (fn: () => void, ms: number) => unknown;
  clearTimer?: (handle: unknown) => void;
}

export function remoteView(turns: readonly Turn[]): RemoteView {
  void turns;
  return { now: null, waiting: [], next: { text: "", disabled: true } };
}

export function createRemote(options: RemoteOptions): Remote {
  void options;
  const nothing = async (): Promise<void> => {};
  return { refresh: nothing, start: () => () => {}, search: nothing, add: nothing, skip: nothing, move: nothing, remove: nothing };
}

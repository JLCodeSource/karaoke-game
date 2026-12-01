// The TV's side of karaoke night: what the screen shows of the queue, which turn to play, and when to move on. The page
// (tv-page.ts) draws; this decides. Everything it needs from outside is passed in, so tests drive it by hand.

import type { PlayerReport } from "./tv-bridge.js";
import type { QueueClient, Turn } from "./queue.js";

/** How many waiting turns the TV lists; the rest are counted. */
export const UPCOMING_SHOWN = 4;
/** How long the final score stays up before the next turn starts. */
export const RESULTS_MS = 8000;

export interface TvView {
  now: Turn | null;
  upcoming: Turn[];
  more: number;
}

/** The TV's screen, as the director drives it. */
export interface TvScreen {
  show(view: TvView): void;
  /** Start this turn in the player, or (null) show the idle screen. */
  play(turn: Turn | null): void;
  /** The live score (final once the song has ended); null clears it. */
  score(value: number | null, final: boolean): void;
  /** Something went wrong (null: it is fine again). */
  problem(text: string | null): void;
}

export interface Director {
  /** Show the queue now. */
  refresh(): Promise<void>;
  /** Follow the queue live; returns a function that stops. */
  start(): () => void;
  /** What the player in the frame said. */
  report(report: PlayerReport): void;
}

export interface DirectorOptions {
  queue: QueueClient;
  screen: TvScreen;
  resultsMs?: number;
  setTimer?: (fn: () => void, ms: number) => unknown;
  clearTimer?: (handle: unknown) => void;
}

export function tvView(turns: readonly Turn[]): TvView {
  void turns;
  return { now: null, upcoming: [], more: 0 };
}

/** "Ann & Bob" and "Title - Artist", for the big lines. */
export function headline(turn: Turn): { who: string; song: string } {
  void turn;
  return { who: "", song: "" };
}

export function createDirector(options: DirectorOptions): Director {
  void options;
  return { refresh: async () => {}, start: () => () => {}, report: () => {} };
}

/** The address phones open for the remote: this server, by the name phones can reach it by. */
export async function remoteUrl({ fetchImpl = (input, init) => fetch(input, init), origin = "" }: { fetchImpl?: typeof fetch; origin?: string } = {}): Promise<string> {
  void fetchImpl;
  return `${origin}/`;
}

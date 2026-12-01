// The TV page (tv.html) runs the existing player (player.html?tv=1) in a frame and hears from it here: the player
// reports its live score and when the song has ended, as window messages to the page that frames it.

import type { Turn } from "./queue.js";

export const REPORT_SOURCE = "karaoke-player";

/** What the player tells the TV page. */
export interface PlayerReport {
  source: typeof REPORT_SOURCE;
  type: "score" | "ended";
  score: number;
}

/** Where reports go: a window (the frame's parent). */
export interface MessageTarget {
  postMessage(message: unknown, targetOrigin: string): void;
}

export interface Reporter {
  score(value: number): void;
  ended(value: number): void;
}

/** The player's side: sends reports to `target`, or nowhere when the player is not on a TV. */
export function createReporter(target: MessageTarget | null, origin: string): Reporter {
  void target;
  void origin;
  return { score() {}, ended() {} };
}

/** The TV page's side: a report from a message's data, or null for anything else. */
export function parseReport(data: unknown): PlayerReport | null {
  void data;
  return null;
}

/** The player's address for a turn on the TV: the turn's own link, in TV mode. */
export function tvPlayerUrl(turn: Pick<Turn, "song_id" | "singers">, options: { debug?: string | null; fakemic?: boolean } = {}): string {
  void turn;
  void options;
  return "";
}

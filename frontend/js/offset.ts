// Lyric timing offset. A song can carry its own offset (set on the server, for lyrics timed to a slightly different
// recording); on top of that the singer can nudge the lyrics earlier or later, and this browser remembers it per song.

export const STEP = 0.25; // seconds per press
export const LIMIT = 30; // the server accepts the same range

import type { KeyValueStorage } from "./types.js";

const key = (songId: string): string => `lyricOffset:${songId}`;

/** Keep an offset in range, rounded to hundredths. */
export function clampOffset(seconds: number): number {
  const bounded = Math.max(-LIMIT, Math.min(LIMIT, Number.isFinite(seconds) ? seconds : 0));
  return Math.round(bounded * 100) / 100;
}

/** This browser's nudge for a song (0 when none, or when storage is unavailable). */
export function loadNudge(songId: string, storage: KeyValueStorage | undefined = globalThis.localStorage): number {
  try {
    const value = Number(storage?.getItem(key(songId)));
    return Number.isFinite(value) ? clampOffset(value) : 0;
  } catch {
    return 0;
  }
}

/** Remember (or forget, for 0) this browser's nudge for a song. */
export function saveNudge(songId: string, seconds: number, storage: KeyValueStorage | undefined = globalThis.localStorage): void {
  try {
    if (seconds) storage?.setItem(key(songId), String(clampOffset(seconds)));
    else storage?.removeItem(key(songId));
  } catch {
    // private browsing or storage disabled: the nudge just lasts for this page
  }
}

/** Where to read the lyrics at playback time `t`: a positive offset shows each lyric later. */
export function lyricTime(t: number, offset: number): number {
  return t - offset;
}

/** "+0.25 s", "-1.5 s", "0 s" */
export function formatOffset(seconds: number): string {
  if (!seconds) return "0 s";
  return `${seconds > 0 ? "+" : ""}${seconds} s`;
}

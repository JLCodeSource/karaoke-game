// How much the player moves: the system's request for less motion, and the player's own low-motion setting.

import { readFlag, writeFlag } from "./number-storage.js";
import type { KeyValueStorage } from "./types.js";

/** Low motion: the player's own setting for fewer, larger steps (a slow link such as a remote desktop). */
const LOW_MOTION_KEY = "karaoke.low-motion";
/** With low motion on, the roll is drawn at most once in this many ms: about eight steps a second. */
export const LOW_MOTION_FRAME_MS = 125;
export const loadLowMotion = (storage: KeyValueStorage | undefined = globalThis.localStorage): boolean => readFlag(LOW_MOTION_KEY, false, storage);
export const saveLowMotion = (on: boolean, storage: KeyValueStorage | undefined = globalThis.localStorage): void => writeFlag(LOW_MOTION_KEY, on, storage);

/** The system-wide request for less motion (a page setting of the operating system or browser). */
const REDUCED_MOTION_QUERY = "(prefers-reduced-motion: reduce)";
export function prefersReducedMotion(win: { matchMedia?: (query: string) => { matches: boolean } } | undefined = globalThis.window): boolean {
  return win?.matchMedia?.(REDUCED_MOTION_QUERY).matches ?? false;
}

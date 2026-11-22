// Key change (pure: no DOM, no audio). A shift of whole semitones moves the melody's note targets; the audio is
// shifted by the mixer's pitch shifter (mix.js). The chosen key is remembered per song in this browser.

import type { KeyValueStorage, Note } from "./types.js";

const KEY = "songKeys";
export const MAX_SHIFT = 6;

export function clampShift(value: unknown): number {
  const n = Math.round(Number(value));
  if (!Number.isFinite(n)) return 0;
  return Math.min(MAX_SHIFT, Math.max(-MAX_SHIFT, n)) || 0;
}

export const describeShift = (shift: number): string => (shift === 0 ? "Original key" : shift > 0 ? `+${shift}` : `−${-shift}`);

/**
 * Move every note's pitch to its original plus `shift`, in place (the scorer and the roll keep their reference to
 * the same array). Returns the original pitches; pass them back in on later calls.
 */
export function applyShift(notes: Note[], shift: number, original: number[] = notes.map((n) => n.pitch)): number[] {
  notes.forEach((n, i) => {
    n.pitch = (original[i] ?? n.pitch) + shift;
  });
  return original;
}

function readAll(storage: KeyValueStorage | undefined): Record<string, unknown> {
  try {
    const all: unknown = JSON.parse(storage?.getItem(KEY) ?? "{}");
    return all && typeof all === "object" && !Array.isArray(all) ? (all as Record<string, unknown>) : {};
  } catch {
    return {};
  }
}

export const loadKey = (songId: string, storage: KeyValueStorage | undefined = globalThis.localStorage): number => clampShift(readAll(storage)[songId] ?? 0);

export function saveKey(songId: string, shift: number, storage: KeyValueStorage | undefined = globalThis.localStorage): void {
  const all = readAll(storage);
  const value = clampShift(shift);
  if (value === 0) delete all[songId];
  else all[songId] = value;
  try {
    storage?.setItem(KEY, JSON.stringify(all));
  } catch {
    // storage unavailable: the key lasts for this page
  }
}

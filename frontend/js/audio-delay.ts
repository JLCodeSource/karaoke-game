// Global audio delay: extra seconds between the audio element's clock and the sound reaching the ear, on top of what the
// browser reports (outputLatency). Bluetooth over remote desktop adds delay no browser can see, so the singer sets it by
// hand once; this browser remembers it for every song.

import type { KeyValueStorage } from "./types.js";

export const AUDIO_DELAY_STEP = 0.05; // seconds per press
export const AUDIO_DELAY_LIMIT = 1.5;

const KEY = "karaoke.audioDelay";

/** Keep a delay in range (never negative), rounded to hundredths. */
export function clampAudioDelay(seconds: number): number {
  const bounded = Math.max(0, Math.min(AUDIO_DELAY_LIMIT, Number.isFinite(seconds) ? seconds : 0));
  return Math.round(bounded * 100) / 100;
}

/** The remembered delay (0 when none, or when storage is unavailable). */
export function loadAudioDelay(storage: KeyValueStorage | undefined = globalThis.localStorage): number {
  try {
    const raw = storage?.getItem(KEY);
    return raw == null ? 0 : clampAudioDelay(Number(raw));
  } catch {
    return 0;
  }
}

/** Remember (or forget, for 0) the delay. */
export function saveAudioDelay(seconds: number, storage: KeyValueStorage | undefined = globalThis.localStorage): void {
  try {
    if (seconds) storage?.setItem(KEY, String(clampAudioDelay(seconds)));
    else storage?.removeItem(KEY);
  } catch {
    // storage disabled: the delay just lasts for this page
  }
}

/** "120 ms" */
export function formatAudioDelay(seconds: number): string {
  return `${Math.round(seconds * 1000)} ms`;
}

// Latency calibration (pure). The singer taps, claps or says "ta" on a row of clicks; the offset between each
// click and the voice onset that follows it is the delay the scorer should allow for (input latency plus reaction).

export interface Frame {
  t: number;
  rms: number;
}

/** Onsets (seconds) in a series of {t, rms} frames: where the level jumps above the recent floor. */
export function detectOnsets(
  frames: Iterable<Frame>,
  { ratio = 3, minRms = 0.03, refractory = 0.3, floorDecay = 0.9 }: { ratio?: number; minRms?: number; refractory?: number; floorDecay?: number } = {},
): number[] {
  const onsets: number[] = [];
  let floor = minRms / ratio;
  let last = -Infinity;
  for (const { t, rms } of frames) {
    if (rms >= minRms && rms > floor * ratio && t - last >= refractory) {
      onsets.push(t);
      last = t;
    }
    floor = rms < floor ? rms : floor * floorDecay + rms * (1 - floorDecay);
  }
  return onsets;
}

/** Median offset between each click and the first onset in [click - early, click + late]; null with too few matches. */
export function estimateLatency(
  clicks: Iterable<number>,
  onsets: readonly number[],
  { early = 0.1, late = 0.6, minMatches = 3 }: { early?: number; late?: number; minMatches?: number } = {},
): number | null {
  const offsets: number[] = [];
  for (const click of clicks) {
    const onset = onsets.find((o) => o >= click - early && o <= click + late);
    if (onset !== undefined) offsets.push(onset - click);
  }
  if (offsets.length < minMatches) return null;
  offsets.sort((a, b) => a - b);
  const mid = offsets.length >> 1;
  return offsets.length % 2 ? (offsets[mid] ?? null) : ((offsets[mid - 1] ?? 0) + (offsets[mid] ?? 0)) / 2;
}

import type { KeyValueStorage } from "./types.js";

const KEY = "karaoke.latency";

/** Remembered latency in seconds (0 when none, or when storage is unavailable). */
export function loadLatency(storage: KeyValueStorage | undefined = globalThis.localStorage): number {
  try {
    const v = Number.parseFloat(storage?.getItem(KEY) ?? "");
    return Number.isFinite(v) ? v : 0;
  } catch {
    return 0;
  }
}

export function saveLatency(seconds: number, storage: KeyValueStorage | undefined = globalThis.localStorage): void {
  try {
    storage?.setItem(KEY, String(seconds));
  } catch {
    /* storage unavailable: the value only lasts for this page */
  }
}

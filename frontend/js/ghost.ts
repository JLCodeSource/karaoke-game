// The ghost line: your best attempt at a song, drawn faintly so you can sing against it. A recorder keeps the sung
// pitch (in the note's octave, as the trail shows it) for the whole song; when the song ends the attempt replaces the
// stored one if it scored higher. Kept in this browser, per song.

import type { KeyValueStorage } from "./types.js";

/** One recorded sample: song time and pitch (null: silent). */
export type GhostPoint = [number, number | null];

export interface Recorder {
  add(t: number, midi: number | null | undefined): void;
  points(): GhostPoint[];
  reset(): void;
}

export interface StoredGhost {
  score: number;
  points: GhostPoint[];
}

export interface GhostRun {
  status: "ghost";
  points: { t: number; midi: number }[];
}

export const MAX_POINTS = 24000; // about 8 minutes at the microphone's frame rate
const MAX_GAP = 0.15; // seconds between points before the line breaks
const key = (songId: string): string => `ghost:${songId}`;
const round = (value: number, step: number): number => Math.round(value / step) * step;

export function createRecorder(): Recorder {
  let points: GhostPoint[] = [];
  return {
    /** Add the pitch at song time t (null: silent). Going back in time drops what came after. */
    add(t: number, midi: number | null | undefined) {
      if (points.length && t <= (points[points.length - 1]?.[0] ?? -Infinity)) points = points.filter(([at]) => at < t);
      if (points.length >= MAX_POINTS) return;
      const time = Number(round(t, 0.01).toFixed(2));
      points.push([time, midi === null || midi === undefined ? null : Number(round(midi, 0.1).toFixed(1))]);
    },
    points: () => points.slice(),
    reset() {
      points = [];
    },
  };
}

export function loadGhost(songId: string, storage: KeyValueStorage | undefined = globalThis.localStorage): StoredGhost | null {
  try {
    const value = JSON.parse(storage?.getItem(key(songId)) ?? "null") as Partial<StoredGhost> | null;
    return value && typeof value.score === "number" && Number.isFinite(value.score) && Array.isArray(value.points) ? { score: value.score, points: value.points } : null;
  } catch {
    return null;
  }
}

/** Keep this attempt if it beat the stored one. Returns { saved, best } (best: the score now stored, or null). */
export function saveIfBest(songId: string, points: readonly GhostPoint[], score: number, storage: KeyValueStorage | undefined = globalThis.localStorage): { saved: boolean; best: number | null } {
  const stored = loadGhost(songId, storage);
  if (!points.some(([, midi]) => midi !== null)) return { saved: false, best: stored?.score ?? null };
  if (stored && stored.score >= score) return { saved: false, best: stored.score };
  try {
    storage?.setItem(key(songId), JSON.stringify({ score, points }));
    return { saved: true, best: score };
  } catch {
    return { saved: false, best: stored?.score ?? null };
  }
}

/** The ghost's points between t0 and t1 as runs for the roll (see trail.js trailPath). */
export function ghostRuns(points: readonly GhostPoint[], t0: number, t1: number): GhostRun[] {
  const runs: GhostRun[] = [];
  let run: GhostRun | null = null;
  let last: number | null = null;
  for (const [t, midi] of points) {
    if (t < t0 - MAX_GAP || t > t1 + MAX_GAP) continue;
    if (midi === null) {
      run = null;
    } else if (run && last !== null && t - last <= MAX_GAP) {
      run.points.push({ t, midi });
    } else {
      run = { status: "ghost", points: [{ t, midi }] };
      runs.push(run);
    }
    last = midi === null ? null : t;
  }
  return runs;
}

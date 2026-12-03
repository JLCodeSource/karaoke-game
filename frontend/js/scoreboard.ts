// The night's scoreboard for the TV: each singer's results since the TV's night began (GET /api/v1/scoreboard/night).

import { readNumber, writeNumber } from "./number-storage.js";
import type { KeyValueStorage } from "./types.js";

/** How long a night lasts on one TV: a TV left on past this starts a new one. */
export const NIGHT_HOURS = 12;

/** One singer's night, as the server adds it up. */
export interface NightEntry {
  name: string;
  total: number;
  songs: number;
  best_combo: number;
  perfects: number;
}

const NIGHT_KEY = "karaoke.tv.night-start";

/** The night's board from the server; empty when it cannot say (the TV carries on without one). */
export async function nightBoard(since: Date, { fetchImpl = (input, init) => fetch(input, init) }: { fetchImpl?: typeof fetch } = {}): Promise<NightEntry[]> {
  try {
    const res = await fetchImpl(`/api/v1/scoreboard/night?since=${encodeURIComponent(since.toISOString())}`);
    return res.ok ? ((await res.json()) as { entries: NightEntry[] }).entries : [];
  } catch {
    return [];
  }
}

/** The singer with the most of `count` (the first on a tie), or null when nobody has any. */
const leader = (entries: readonly NightEntry[], count: (entry: NightEntry) => number): NightEntry | null =>
  entries.reduce<NightEntry | null>((best, entry) => (count(entry) > (best ? count(best) : 0) ? entry : best), null);

/** The night's best combo and most Perfects. */
export function nightLeaders(entries: readonly NightEntry[]): { bestCombo: NightEntry | null; mostPerfects: NightEntry | null } {
  return { bestCombo: leader(entries, (e) => e.best_combo), mostPerfects: leader(entries, (e) => e.perfects) };
}

/** When this TV's night began: kept in `storage` so a reload carries on, and new once NIGHT_HOURS have passed. */
export function nightStart(storage: KeyValueStorage | undefined, now: number): Date {
  const began = readNumber(NIGHT_KEY, 0, storage);
  if (began && now - began < NIGHT_HOURS * 3_600_000) return new Date(began);
  writeNumber(NIGHT_KEY, now, storage);
  return new Date(now);
}

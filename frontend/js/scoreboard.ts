// The night's scoreboard for the TV: each singer's results since the TV's night began (GET /api/v1/scoreboard/night).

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

export async function nightBoard(_since: Date, _options: { fetchImpl?: typeof fetch } = {}): Promise<NightEntry[]> {
  return [];
}

export function nightLeaders(_entries: readonly NightEntry[]): { bestCombo: NightEntry | null; mostPerfects: NightEntry | null } {
  return { bestCombo: null, mostPerfects: null };
}

export function nightStart(_storage: KeyValueStorage | undefined, now: number): Date {
  return new Date(now);
}

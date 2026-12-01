// Best scores per song, kept in this browser: a small leaderboard for a karaoke night on one machine.

import type { ComboResult } from "./combo.js";
import { JUDGEMENTS, type Tally } from "./judgement.js";
import type { KeyValueStorage } from "./types.js";

/** One entry on a board; `at` is milliseconds since the epoch. */
export interface BoardEntry {
  name: string;
  score: number;
  at: number;
  judgements?: Tally; // the per-note judgements of that performance, when it had them
  combo?: ComboResult; // its best combo and combo score, when it had them
}

export interface RecordedScore {
  board: BoardEntry[];
  rank: number | null;
  best: boolean;
  personalBest: boolean;
}

export const KEEP = 10; // entries remembered per song
export const SHOW = 5; // entries shown on the results screen
const NAME_KEY = "singerName";
const boardKey = (songId: string): string => `scores:${songId}`;

function read<T>(storage: KeyValueStorage | undefined, key: string, fallback: T): T {
  try {
    const raw = storage?.getItem(key);
    return raw === null || raw === undefined ? fallback : (JSON.parse(raw) as T);
  } catch {
    return fallback;
  }
}

function write(storage: KeyValueStorage | undefined, key: string, value: unknown): void {
  try {
    storage?.setItem(key, JSON.stringify(value));
  } catch {
    // storage unavailable: the board lasts for this page
  }
}

/** A song's board, best first. Entries are { name, score, at } (at: milliseconds since the epoch). */
export function loadBoard(songId: string, storage: KeyValueStorage | undefined = globalThis.localStorage): BoardEntry[] {
  const board = read<unknown>(storage, boardKey(songId), []);
  return Array.isArray(board)
    ? (board as BoardEntry[]).filter((e) => e && typeof e.name === "string" && Number.isFinite(e.score)).map(withValidTally).map(withValidCombo).sort(byScore)
    : [];
}

const isTally = (value: unknown): value is Tally =>
  typeof value === "object" && value !== null && JUDGEMENTS.every((j) => Number.isFinite((value as Record<string, unknown>)[j]));

/** The entry as it is, minus a `judgements` field that is not a full tally. */
function withValidTally(entry: BoardEntry): BoardEntry {
  if (entry.judgements === undefined || isTally(entry.judgements)) return entry;
  const { judgements: _dropped, ...rest } = entry;
  return rest;
}

const isCombo = (value: unknown): value is ComboResult =>
  typeof value === "object" && value !== null && Number.isFinite((value as ComboResult).best) && Number.isFinite((value as ComboResult).score);

/** The entry as it is, minus a `combo` field that is not a best and a score. */
function withValidCombo(entry: BoardEntry): BoardEntry {
  if (entry.combo === undefined || isCombo(entry.combo)) return entry;
  const { combo: _dropped, ...rest } = entry;
  return rest;
}

function byScore(a: BoardEntry, b: BoardEntry): number {
  return b.score - a.score || a.at - b.at; // ties: the earlier score stays ahead
}

const asText = (value: unknown): string => String((value as string | null | undefined) ?? "");

/** A name to show: trimmed, at most 24 characters, "Singer" when empty. */
export function cleanName(name: unknown): string {
  const trimmed = asText(name).trim().replace(/\s+/g, " ").slice(0, 24);
  return trimmed || "Singer";
}

/**
 * Add a finished performance. Returns { board, rank, best, personalBest }: rank is 1-based (null if it did not make
 * the kept list), best says it tops the song's board, personalBest that it beats this singer's earlier scores.
 */
export function recordScore(
  songId: string,
  { name, score, at = Date.now(), judgements, combo }: { name: unknown; score: number; at?: number; judgements?: Tally; combo?: ComboResult },
  storage: KeyValueStorage | undefined = globalThis.localStorage,
): RecordedScore {
  const entry: BoardEntry = { name: cleanName(name), score: Math.round(score), at, ...(judgements && { judgements }), ...(combo && { combo }) };
  const before = loadBoard(songId, storage);
  const mine = before.filter((e) => e.name.toLowerCase() === entry.name.toLowerCase());
  const board = [...before, entry].sort(byScore).slice(0, KEEP);
  write(storage, boardKey(songId), board);
  const index = board.indexOf(entry);
  return {
    board,
    rank: index === -1 ? null : index + 1,
    best: index === 0,
    personalBest: mine.length > 0 && mine.every((e) => entry.score > e.score),
  };
}

export function loadSingerName(storage: KeyValueStorage | undefined = globalThis.localStorage): string {
  return read<string>(storage, NAME_KEY, "");
}

export function saveSingerName(name: unknown, storage: KeyValueStorage | undefined = globalThis.localStorage): void {
  write(storage, NAME_KEY, asText(name).slice(0, 24));
}

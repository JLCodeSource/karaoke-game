// Scores on the server for signed-in players: save a result, read a song's board.

import type { KeyValueStorage } from "./types.js";

type FetchOptions = { fetchImpl?: typeof fetch };
const defaultFetch: typeof fetch = (input, init) => fetch(input, init);

/** What the server answers when a result is saved. */
export interface SavedResult {
  rank: number;
  personal_best: boolean;
  [field: string]: unknown;
}

export interface LeaderboardEntry {
  name?: string;
  score: number;
  [field: string]: unknown;
}

export interface GuestResult {
  claim_token: string;
  [field: string]: unknown;
}

export async function saveResult(songId: string, score: number, details: object = {}, { fetchImpl = defaultFetch }: FetchOptions = {}): Promise<SavedResult> {
  const res = await fetchImpl("/api/v1/performances", {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ song_id: songId, score, details }),
  });
  if (!res.ok) throw new Error(`Could not save the score (${res.status})`);
  return (await res.json()) as SavedResult;
}

/** Whose a turn's result became: a player's account, or a guest's name. */
export interface SavedSinger {
  name: string;
  player: boolean;
}

/** The TV's save of the turn it played: the server keeps it for the turn's singers. */
export async function saveTurnResult(entryId: string, score: number, details: object, options: FetchOptions = {}): Promise<SavedSinger[]> {
  const { fetchImpl = defaultFetch } = options;
  const res = await fetchImpl(`/api/v1/queue/${encodeURIComponent(entryId)}/result`, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ score, details }),
  });
  if (!res.ok) throw new Error(`Could not save the score (${res.status})`);
  return ((await res.json()) as { saved: SavedSinger[] }).saved;
}

export async function songBoard(songId: string, { limit = 5, fetchImpl = defaultFetch }: FetchOptions & { limit?: number } = {}): Promise<LeaderboardEntry[]> {
  const res = await fetchImpl(`/api/v1/songs/${encodeURIComponent(songId)}/leaderboard?limit=${limit}`, { credentials: "same-origin" });
  if (!res.ok) return [];
  return ((await res.json()) as { entries: LeaderboardEntry[] }).entries;
}

/** One line about a saved result: "New personal best - 2nd on this song". */
export function describeSaved({ rank, personal_best: best }: { rank: number; personal_best: boolean }): string {
  const place = `${rank}${rank % 10 === 1 && rank !== 11 ? "st" : rank % 10 === 2 && rank !== 12 ? "nd" : rank % 10 === 3 && rank !== 13 ? "rd" : "th"}`;
  return `${best ? "New personal best - " : ""}${place} on this song`;
}

const GUEST_KEY = "karaoke.guest";

function guestStore(storage: KeyValueStorage | undefined): (KeyValueStorage) | null {
  try {
    return storage ?? globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

/** Keep a score under a guest's name, without an account; the claim token is remembered in this browser. */
export async function saveGuestResult(
  name: string,
  songId: string,
  score: number,
  details: object = {},
  { fetchImpl = defaultFetch, storage }: FetchOptions & { storage?: KeyValueStorage } = {},
): Promise<GuestResult> {
  const store = guestStore(storage);
  const claim = store?.getItem(GUEST_KEY) ?? undefined;
  const res = await fetchImpl("/api/v1/guest-performances", {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, song_id: songId, score, details, claim_token: claim }),
  });
  if (!res.ok) throw new Error(`Could not save the score (${res.status})`);
  const saved = (await res.json()) as GuestResult;
  store?.setItem(GUEST_KEY, saved.claim_token);
  return saved;
}

/** After signing in: take this browser's guest scores (if any) for the player. Returns how many were claimed. */
export async function claimGuestScores({ fetchImpl = defaultFetch, storage }: FetchOptions & { storage?: KeyValueStorage } = {}): Promise<number> {
  const store = guestStore(storage);
  const token = store?.getItem(GUEST_KEY);
  if (!token) return 0;
  const res = await fetchImpl("/api/v1/me/claim", {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ claim_token: token }),
  });
  if (!res.ok) return 0;
  store?.removeItem(GUEST_KEY);
  return ((await res.json()) as { claimed: number }).claimed;
}

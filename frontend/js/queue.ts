// The shared karaoke night queue, kept by the game server so every screen sees the same turns. A turn is a song plus
// who sings it; nobody named means open to anyone. Pure helpers for names and links, and a small API client with a
// live subscription (server-sent events).

import { describeError, responseDetail } from "./errors.js";

export const MAX_SINGERS = 4;

/** One turn in the queue (docs/api.md). */
export interface Turn {
  entry_id: string;
  song_id: string;
  title: string;
  artist?: string | null;
  singers?: string[] | null;
  status?: string;
  /** This browser queued it: it may move or remove it (a host may change any turn). */
  mine?: boolean;
  /** A signed-in singer queued it for themself: its result and video go to their account (never says whose). */
  has_account?: boolean;
  /** How long another phone may still join it as a duet. */
  duet_seconds?: number | null;
  /** How long another phone may still ask to take it over. */
  takeover_seconds?: number | null;
  /** Who is asking; told only to the queuer and hosts. */
  takeover_by?: string | null;
}

/** The whole queue as GET /api/v1/queue answers. */
export interface QueueSnapshot {
  version: number;
  turns: Turn[];
  /** The viewer is a host: they may move or remove any turn. */
  host?: boolean;
}

export interface QueueClient {
  list(): Promise<QueueSnapshot>;
  add(songId: string, singers: string[], options?: { fair?: boolean }): Promise<Turn | null>;
  /** The server answers 204: nothing comes back (the queue event says what changed). */
  move(entryId: string, by: number): Promise<null>;
  remove(entryId: string): Promise<null>;
  /** Join the turn being sung, as its second singer. */
  join(entryId: string, name: string): Promise<Turn | null>;
  /** Ask for the turn being sung; its queuer answers. */
  takeover(entryId: string, name: string): Promise<Turn | null>;
  answer(entryId: string, accept: boolean): Promise<null>;
  next(): Promise<Turn | null>;
  subscribe(onChange: () => void): () => void;
}

export interface QueueClientOptions {
  base?: string;
  fetchImpl?: typeof fetch;
  EventSourceImpl?: typeof EventSource | null | undefined;
}

/** "Ann, Bob" / "Ann & Bob" / "Ann and Bob" -> ["Ann", "Bob"]; blank -> [] (anyone). */
export function parseSingers(text: unknown): string[] {
  const seen = new Set<string>();
  const names: string[] = [];
  for (const raw of String(text ?? "").split(/,|&|\band\b/i)) {
    const name = raw.trim().replace(/\s+/g, " ").slice(0, 24);
    if (name && !seen.has(name.toLowerCase())) {
      seen.add(name.toLowerCase());
      names.push(name);
    }
  }
  return names.slice(0, MAX_SINGERS);
}

/** "Anyone", "Ann", "Ann & Bob", "Ann, Bob & Cat". */
export function describeSingers(singers: readonly string[] | null | undefined): string {
  if (!singers?.length) return "Anyone";
  if (singers.length === 1) return singers[0] ?? "Anyone";
  return `${singers.slice(0, -1).join(", ")} & ${singers.at(-1)}`;
}

export const describeTurn = (turn: Pick<Turn, "singers" | "title">): string => `${describeSingers(turn.singers)} - ${turn.title}`;

/** The player URL for a turn; the singers travel along so the player can show them. */
export function turnUrl(turn: Pick<Turn, "song_id" | "singers">, debug: string | null = null): string {
  const params = new URLSearchParams({ id: turn.song_id });
  if (turn.singers?.length) params.set("singer", describeSingers(turn.singers));
  params.set("queue", "1");
  if (debug !== null) params.set("debug", debug);
  return `?${params}`;
}

/** Whether this browser may move or remove the turn: it queued it, or the viewer is a host (the server enforces it). */
export const mayChange = (turn: Pick<Turn, "mine">, host: boolean | undefined): boolean => host === true || turn.mine === true;

export const nextWaiting = (turns: readonly Turn[]): Turn | null => turns.find((t) => t.status === "waiting") ?? null;

export class QueueUnavailable extends Error {}

/** `task`, run so that a call made while it is still running waits for it: bursts of queue events do not overlap. */
export function inOrder(task: () => Promise<void>): () => Promise<void> {
  let last: Promise<void> = Promise.resolve();
  return () => (last = last.then(task, task));
}

/** What to tell people when a queue request failed. */
export const describeQueueError = (err: unknown): string => (err instanceof QueueUnavailable ? "The shared queue needs the catalog database." : describeError(err));

/** The queue API. `fetchImpl` and `EventSourceImpl` are injectable for tests. */
export function createQueueClient({ base = "", fetchImpl = (input, init) => fetch(input, init), EventSourceImpl = globalThis.EventSource }: QueueClientOptions = {}): QueueClient {
  async function call<T>(path: string, { method = "GET", body }: { method?: string; body?: unknown } = {}): Promise<T | null> {
    const res = await fetchImpl(`${base}/api/v1/queue${path}`, {
      method,
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });
    if (res.status === 503) throw new QueueUnavailable("The shared queue needs the catalog database");
    if (!res.ok) {
      throw new Error((await responseDetail(res)) ?? `Queue request failed (${res.status})`);
    }
    return res.status === 204 ? null : ((await res.json()) as T);
  }
  /** A change the server answers 204. */
  const send = async (path: string, options: { method: string; body?: unknown }): Promise<null> => {
    await call(path, options);
    return null;
  };
  return {
    list: async () => (await call<QueueSnapshot>("")) ?? { version: 0, turns: [] },
    add: (songId, singers, { fair = false } = {}) => call<Turn>("", { method: "POST", body: { song_id: songId, singers, fair } }),
    move: (entryId, by) => send(`/${encodeURIComponent(entryId)}/move`, { method: "POST", body: { by } }),
    remove: (entryId) => send(`/${encodeURIComponent(entryId)}`, { method: "DELETE" }),
    join: (entryId, name) => call<Turn>(`/${encodeURIComponent(entryId)}/duet`, { method: "POST", body: { name } }),
    takeover: (entryId, name) => call<Turn>(`/${encodeURIComponent(entryId)}/takeover`, { method: "POST", body: { name } }),
    answer: (entryId, accept) => send(`/${encodeURIComponent(entryId)}/takeover/answer`, { method: "POST", body: { accept } }),
    next: async () => (await call<{ turn: Turn | null }>("/next", { method: "POST" }))?.turn ?? null,
    /** Call `onChange` whenever the queue changes anywhere; returns a function that stops listening. */
    subscribe(onChange: () => void) {
      if (!EventSourceImpl) return () => {};
      const source = new EventSourceImpl(`${base}/api/v1/queue/events`);
      source.addEventListener("queue", () => onChange());
      return () => source.close();
    },
  };
}

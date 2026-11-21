// The shared karaoke night queue, kept by the game server so every screen sees the same turns. A turn is a song plus
// who sings it; nobody named means open to anyone. Pure helpers for names and links, and a small API client with a
// live subscription (server-sent events).

export const MAX_SINGERS = 4;

/** "Ann, Bob" / "Ann & Bob" / "Ann and Bob" -> ["Ann", "Bob"]; blank -> [] (anyone). */
export function parseSingers(text) {
  const seen = new Set();
  const names = [];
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
export function describeSingers(singers) {
  if (!singers?.length) return "Anyone";
  if (singers.length === 1) return singers[0];
  return `${singers.slice(0, -1).join(", ")} & ${singers.at(-1)}`;
}

export const describeTurn = (turn) => `${describeSingers(turn.singers)} - ${turn.title}`;

/** The player URL for a turn; the singers travel along so the player can show them. */
export function turnUrl(turn) {
  const params = new URLSearchParams({ id: turn.song_id });
  if (turn.singers?.length) params.set("singer", describeSingers(turn.singers));
  params.set("queue", "1");
  return `?${params}`;
}

export const nextWaiting = (turns) => turns.find((t) => t.status === "waiting") ?? null;

export class QueueUnavailable extends Error {}

/** The queue API. `fetchImpl` and `EventSourceImpl` are injectable for tests. */
export function createQueueClient({ base = "", fetchImpl = (...a) => fetch(...a), EventSourceImpl = globalThis.EventSource } = {}) {
  async function call(path, { method = "GET", body } = {}) {
    const res = await fetchImpl(`${base}/api/v1/queue${path}`, {
      method,
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });
    if (res.status === 503) throw new QueueUnavailable("The shared queue needs the catalog database");
    if (!res.ok) {
      const detail = await res.json().then((j) => j.detail, () => null);
      throw new Error(typeof detail === "string" ? detail : `Queue request failed (${res.status})`);
    }
    return res.status === 204 ? null : res.json();
  }
  return {
    list: () => call(""),
    add: (songId, singers, { fair = false } = {}) => call("", { method: "POST", body: { song_id: songId, singers, fair } }),
    move: (entryId, by) => call(`/${encodeURIComponent(entryId)}/move`, { method: "POST", body: { by } }),
    remove: (entryId) => call(`/${encodeURIComponent(entryId)}`, { method: "DELETE" }),
    next: async () => (await call("/next", { method: "POST" })).turn,
    /** Call `onChange` whenever the queue changes anywhere; returns a function that stops listening. */
    subscribe(onChange) {
      if (!EventSourceImpl) return () => {};
      const source = new EventSourceImpl(`${base}/api/v1/queue/events`);
      source.addEventListener("queue", () => onChange());
      return () => source.close();
    },
  };
}

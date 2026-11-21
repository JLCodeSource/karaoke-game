// The karaoke night queue: who sings what next, kept in this browser (one shared screen). Pure functions over a
// plain array of { singer, songId, title }; app.js stores it and draws it.

const KEY = "singerQueue";
export const MAX_ENTRIES = 50;

export function loadQueue(storage = globalThis.localStorage) {
  try {
    const value = JSON.parse(storage?.getItem(KEY) ?? "[]");
    return Array.isArray(value) ? value.filter((e) => e && e.songId && e.title) : [];
  } catch {
    return [];
  }
}

export function saveQueue(queue, storage = globalThis.localStorage) {
  try {
    storage?.setItem(KEY, JSON.stringify(queue));
  } catch {
    // storage unavailable: the queue lasts for this page
  }
}

/** Add a turn at the end (singer name tidied; "Singer" when empty). */
export function enqueue(queue, { singer, songId, title }) {
  if (queue.length >= MAX_ENTRIES) return queue;
  const name = String(singer ?? "").trim().replace(/\s+/g, " ").slice(0, 24) || "Singer";
  return [...queue, { singer: name, songId: String(songId), title: String(title) }];
}

export function removeAt(queue, index) {
  return queue.filter((_, i) => i !== index);
}

/** Move one turn up (delta -1) or down (+1); out-of-range moves change nothing. */
export function move(queue, index, delta) {
  const to = index + delta;
  if (index < 0 || index >= queue.length || to < 0 || to >= queue.length) return queue;
  const copy = [...queue];
  [copy[index], copy[to]] = [copy[to], copy[index]];
  return copy;
}

/** Take the first turn: [turn or null, the rest]. */
export function takeNext(queue) {
  return queue.length ? [queue[0], queue.slice(1)] : [null, queue];
}

/** The player URL for a turn (the singer travels along, so the player can show and score them). */
export function turnUrl(turn) {
  const params = new URLSearchParams({ id: turn.songId, singer: turn.singer, queue: "1" });
  return `?${params}`;
}

/** Turns per singer, to spot who has not sung yet. */
export function countBySinger(queue) {
  const counts = new Map();
  for (const turn of queue) counts.set(turn.singer, (counts.get(turn.singer) ?? 0) + 1);
  return counts;
}

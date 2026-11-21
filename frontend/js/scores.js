// Best scores per song, kept in this browser: a small leaderboard for a karaoke night on one machine.

export const KEEP = 10; // entries remembered per song
export const SHOW = 5; // entries shown on the results screen
const NAME_KEY = "singerName";
const boardKey = (songId) => `scores:${songId}`;

function read(storage, key, fallback) {
  try {
    const raw = storage?.getItem(key);
    return raw === null || raw === undefined ? fallback : JSON.parse(raw);
  } catch {
    return fallback;
  }
}

function write(storage, key, value) {
  try {
    storage?.setItem(key, JSON.stringify(value));
  } catch {
    // storage unavailable: the board lasts for this page
  }
}

/** A song's board, best first. Entries are { name, score, at } (at: milliseconds since the epoch). */
export function loadBoard(songId, storage = globalThis.localStorage) {
  const board = read(storage, boardKey(songId), []);
  return Array.isArray(board)
    ? board.filter((e) => e && typeof e.name === "string" && Number.isFinite(e.score)).sort(byScore)
    : [];
}

function byScore(a, b) {
  return b.score - a.score || a.at - b.at; // ties: the earlier score stays ahead
}

/** A name to show: trimmed, at most 24 characters, "Singer" when empty. */
export function cleanName(name) {
  const trimmed = String(name ?? "").trim().replace(/\s+/g, " ").slice(0, 24);
  return trimmed || "Singer";
}

/**
 * Add a finished performance. Returns { board, rank, best, personalBest }: rank is 1-based (null if it did not make
 * the kept list), best says it tops the song's board, personalBest that it beats this singer's earlier scores.
 */
export function recordScore(songId, { name, score, at = Date.now() }, storage = globalThis.localStorage) {
  const entry = { name: cleanName(name), score: Math.round(score), at };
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

export function loadSingerName(storage = globalThis.localStorage) {
  return read(storage, NAME_KEY, "");
}

export function saveSingerName(name, storage = globalThis.localStorage) {
  write(storage, NAME_KEY, String(name ?? "").slice(0, 24));
}

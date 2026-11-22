// Scores on the server for signed-in players: save a result, read a song's board.

export async function saveResult(songId, score, details = {}, { fetchImpl = (...a) => fetch(...a) } = {}) {
  const res = await fetchImpl("/api/v1/performances", {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ song_id: songId, score, details }),
  });
  if (!res.ok) throw new Error(`Could not save the score (${res.status})`);
  return res.json();
}

export async function songBoard(songId, { limit = 5, fetchImpl = (...a) => fetch(...a) } = {}) {
  const res = await fetchImpl(`/api/v1/songs/${encodeURIComponent(songId)}/leaderboard?limit=${limit}`, { credentials: "same-origin" });
  if (!res.ok) return [];
  return (await res.json()).entries;
}

/** One line about a saved result: "New personal best - 2nd on this song". */
export function describeSaved({ rank, personal_best: best }) {
  const place = `${rank}${rank % 10 === 1 && rank !== 11 ? "st" : rank % 10 === 2 && rank !== 12 ? "nd" : rank % 10 === 3 && rank !== 13 ? "rd" : "th"}`;
  return `${best ? "New personal best - " : ""}${place} on this song`;
}

const GUEST_KEY = "karaoke.guest";

function guestStore(storage) {
  try {
    return storage ?? globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

/** Keep a score under a guest's name, without an account; the claim token is remembered in this browser. */
export async function saveGuestResult(name, songId, score, details = {}, { fetchImpl = (...a) => fetch(...a), storage } = {}) {
  const store = guestStore(storage);
  const claim = store?.getItem(GUEST_KEY) ?? undefined;
  const res = await fetchImpl("/api/v1/guest-performances", {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, song_id: songId, score, details, claim_token: claim }),
  });
  if (!res.ok) throw new Error(`Could not save the score (${res.status})`);
  const saved = await res.json();
  store?.setItem(GUEST_KEY, saved.claim_token);
  return saved;
}

/** After signing in: take this browser's guest scores (if any) for the player. Returns how many were claimed. */
export async function claimGuestScores({ fetchImpl = (...a) => fetch(...a), storage } = {}) {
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
  store.removeItem(GUEST_KEY);
  return (await res.json()).claimed;
}

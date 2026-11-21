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

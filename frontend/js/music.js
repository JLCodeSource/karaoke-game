// Your music folder (pure helpers and a fetch wrapper; music-page.js draws the page).

/** 3:07 for 187.4 seconds; "" when unknown. */
export function formatDuration(seconds) {
  if (!Number.isFinite(seconds) || seconds <= 0) return "";
  const s = Math.round(seconds);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/** What a file already has for lyrics, in words. */
export function lyricsLabel(file) {
  if (!file.lyrics) return "No lyrics";
  const kind = file.lyrics === "synced" ? "Timed lyrics" : "Lyrics, not timed";
  return file.lyrics_from ? `${kind} (${file.lyrics_from})` : kind;
}

export const artUrl = (file, base = "") => (file.art_from ? `${base}/api/v1/music/art?path=${encodeURIComponent(file.path)}` : null);

/** One line for a file: "Artist - Title" or just the title. */
export const describeFile = (file) => (file.artist ? `${file.artist} - ${file.title}` : file.title);

export async function listMusic(q = "", { base = "", fetchImpl = (...a) => fetch(...a) } = {}) {
  const params = q.trim() ? `?${new URLSearchParams({ q: q.trim() })}` : "";
  const res = await fetchImpl(`${base}/api/v1/music${params}`);
  if (!res.ok) throw new Error(`Could not read the music folder (${res.status})`);
  return res.json();
}

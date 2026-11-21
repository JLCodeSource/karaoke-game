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

/** Whether the internet could add something: timed lyrics, or a cover. */
export const needsLookup = (file) => file.lyrics !== "synced" || !file.art_from;

/** What a lookup found for the lyrics column, in words; null when it found no lyrics. */
export function foundLyricsLabel(result) {
  const found = result?.lyrics;
  if (!found) return null;
  const kind = found.kind === "synced" ? "Timed lyrics found" : "Lyrics found, not timed";
  const caution = found.fit === "approx" ? " - timing may be a little off" : "";
  return `${kind} (${found.source}, ${found.lines} lines)${caution}`;
}

export async function enrichFile(path, { base = "", fetchImpl = (...a) => fetch(...a) } = {}) {
  const res = await fetchImpl(`${base}/api/v1/music/enrich`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path }),
  });
  if (!res.ok) {
    const detail = await res.json().then((j) => j.detail, () => null);
    throw new Error(typeof detail === "string" ? detail : `Lookup failed (${res.status})`);
  }
  return res.json();
}

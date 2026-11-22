// Song loading. Real mode talks to karaoke_app (/songs/{id}); mock mode needs no backend.
import { normalizeLyrics, groupWordsIntoLines } from "./sync.js";

/** Turn the API payload into what the UI needs. Audio URLs are the /data/* routes (the API's minio:// urls are not browser-playable). */
export function normalizeSong(raw, { base = "" } = {}) {
  const id = raw.song_id ?? raw.id;
  const notes = (raw.melody_notes ?? [])
    .filter((n) => Number.isFinite(n.pitch) && Number.isFinite(n.start))
    .map((n) => ({ pitch: n.pitch, start: n.start, duration: n.duration > 0 ? n.duration : 0.1 }))
    .sort((a, b) => a.start - b.start);
  const end = notes.reduce((m, n) => Math.max(m, n.start + n.duration), 0);
  const { words, timed } = normalizeLyrics(raw.lyrics, end);
  return {
    id,
    title: raw.title ?? id,
    artist: raw.artist ?? null,
    notes,
    lyricsTimed: timed,
    lines: groupWordsIntoLines(words),
    audioUrl: raw.audioBlobUrl ?? `${base}/data/accompaniment/${id}`,
    vocalUrl: raw.vocal_audio_url ? `${base}/data/vocals/${id}` : null,
    lyricsAligned: raw.lyrics_aligned === true,
    lyricOffset: Number.isFinite(raw.lyric_offset) ? raw.lyric_offset : 0,
  };
}

export async function fetchSong(id, { base = "", fetchImpl = fetch } = {}) {
  const res = await fetchImpl(`${base}/songs/${encodeURIComponent(id)}`);
  if (res.status === 409) throw new Error("Song is still being processed - try again shortly.");
  if (res.status === 404) throw new Error("Song not found.");
  if (!res.ok) throw new Error(`Failed to load song (${res.status})`);
  return normalizeSong(await res.json(), { base });
}

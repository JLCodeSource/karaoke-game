// Song loading. Real mode talks to karaoke_app (/songs/{id}); mock mode needs no backend.
import { normalizeLyrics, groupWordsIntoLines, withWordTimes } from "./sync.js";
import type { Note, Song } from "./types.js";

/** The song payload as the API sends it (docs/api.md); every field may be missing. */
export interface RawSong {
  song_id?: string;
  id?: string;
  title?: string;
  artist?: string | null;
  melody_notes?: { pitch?: number; start?: number; duration?: number }[];
  lyrics?: unknown;
  audioBlobUrl?: string;
  vocal_audio_url?: string | null;
  lyric_offset?: number;
  cover_url?: string | null;
  lyrics_aligned?: boolean;
  lyric_words?: unknown;
  plain_lyrics?: string[];
  lyrics_status?: string | null;
  lyrics_reason?: string | null;
  [field: string]: unknown;
}

/** Turn the API payload into what the UI needs. Audio URLs are the /data/* routes (the API's minio:// urls are not browser-playable). */
export function normalizeSong(raw: RawSong, { base = "" }: { base?: string } = {}): Song {
  const id = raw.song_id ?? raw.id ?? "";
  const notes: Note[] = (raw.melody_notes ?? [])
    .flatMap((n) =>
      typeof n.pitch === "number" && Number.isFinite(n.pitch) && typeof n.start === "number" && Number.isFinite(n.start)
        ? [{ pitch: n.pitch, start: n.start, duration: n.duration !== undefined && n.duration > 0 ? n.duration : 0.1 }]
        : [],
    )
    .sort((a, b) => a.start - b.start);
  const end = notes.reduce((m, n) => Math.max(m, n.start + n.duration), 0);
  const hasTimed = Array.isArray(raw.lyrics) ? raw.lyrics.length > 0 : raw.lyrics != null;
  const plain = !hasTimed && raw.plain_lyrics?.length ? raw.plain_lyrics : null; // untimed until aligned to the vocals
  const { words, timed } = normalizeLyrics(plain ?? raw.lyrics, end);
  return {
    id,
    title: raw.title ?? id,
    artist: raw.artist ?? null,
    notes,
    lyricsTimed: timed,
    lines: withWordTimes(groupWordsIntoLines(words), raw.lyric_words),
    audioUrl: raw.audioBlobUrl ?? `${base}/data/accompaniment/${id}`,
    vocalUrl: raw.vocal_audio_url ? `${base}/data/vocals/${id}` : null,
    coverUrl: raw.cover_url ? `${base}${raw.cover_url}` : null,
    lyricsAligned: raw.lyrics_aligned === true,
    lyricsMissing: words.length === 0 && raw.lyrics_status === "not_found" ? (raw.lyrics_reason ?? "No lyrics were found for this song.") : null,
    lyricOffset: typeof raw.lyric_offset === "number" && Number.isFinite(raw.lyric_offset) ? raw.lyric_offset : 0,
  };
}

export async function fetchSong(id: string, { base = "", fetchImpl = fetch }: { base?: string; fetchImpl?: typeof fetch } = {}): Promise<Song> {
  const res = await fetchImpl(`${base}/songs/${encodeURIComponent(id)}`);
  if (res.status === 409) throw new Error("Song is still being processed - try again shortly.");
  if (res.status === 404) throw new Error("Song not found.");
  if (!res.ok) throw new Error(`Failed to load song (${res.status})`);
  return normalizeSong((await res.json()) as RawSong, { base });
}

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
  lyrics_aligned?: boolean;
  lyric_words?: unknown;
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
  const { words, timed } = normalizeLyrics(raw.lyrics, end);
  return {
    id,
    title: raw.title ?? id,
    artist: raw.artist ?? null,
    notes,
    lyricsTimed: timed,
    lines: withWordTimes(groupWordsIntoLines(words), raw.lyric_words),
    audioUrl: raw.audioBlobUrl ?? `${base}/data/accompaniment/${id}`,
    vocalUrl: raw.vocal_audio_url ? `${base}/data/vocals/${id}` : null,
    lyricsAligned: raw.lyrics_aligned === true,
    lyricsMissing: null, // stub: the behaviour comes in the next commit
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

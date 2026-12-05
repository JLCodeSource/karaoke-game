// The listening lab: blind A/B of separation options on one excerpt of a library song. Pure helpers; lab-page.ts wires them.
import { describeError, responseDetail } from "./errors.js";
import { describeOption, stemUrls } from "./stem-options.js";

export type Stem = "vocals" | "backing";

export interface LabSong {
  id: string;
  artist: string;
  title: string;
}

export interface Excerpt {
  start: number;
  duration: number;
}

export interface Candidate {
  label: string;
  option: string;
}

export interface RatingBody {
  song_id: string;
  artist: string;
  title: string;
  excerpt_start: number;
  excerpt_duration: number;
  option: string;
  stem: Stem;
  score: number;
}

export type Saved = { ok: true } | { ok: false; message: string };

/** What the lab plays until the user picks another start and length: a minute from 0:45, past most intros. */
export const DEFAULT_EXCERPT: Excerpt = { start: 45, duration: 60 };
const MIN_SECONDS = 1;

/** States of an option that is not stored yet but may still come (GET /songs/{id}/status `options`). */
const COMING = new Set(["pending", "processing"]);

/** "A", "A and B", "A, B and C". */
const inWords = (names: readonly string[]): string => (names.length < 2 ? (names[0] ?? "") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`);

/**
 * Why a song with fewer than two options cannot be compared yet, and what to do instead: wait for the options still
 * being separated, or choose a song imported from the music folder (those are separated several ways).
 */
export function oneOptionNote(ready: readonly string[], states: Readonly<Record<string, string>> | null): string {
  const have = ready[0] ? describeOption(ready[0]) : "none";
  const coming = Object.entries(states ?? {}).filter(([option, state]) => COMING.has(state) && !ready.includes(option));
  if (coming.length) {
    const one = coming.length === 1;
    return `Only ${have} is ready so far. ${inWords(coming.map(([option]) => describeOption(option)))} ${one ? "is" : "are"} still being separated: come back when ${one ? "it is" : "they are"} done.`;
  }
  return `This song has one separation, ${have}, so there is nothing to compare. Songs imported from Your music are separated several ways: choose one of those.`;
}

/** The options under letters in a random order, so the listener cannot tell which is which. */
export function blindCandidates(options: readonly string[], random: () => number = Math.random): Candidate[] {
  const shuffled = [...options];
  for (let i = shuffled.length - 1; i > 0; i--) {
    const j = Math.floor(random() * (i + 1));
    [shuffled[i], shuffled[j]] = [shuffled[j] as string, shuffled[i] as string];
  }
  return shuffled.map((option, i) => ({ label: String.fromCharCode(65 + i), option }));
}

/** An excerpt that lies inside the song: it starts at 0 or later and ends by the song's length (when known). */
export function clampExcerpt(start: number, duration_: number, songLength: number | null): Excerpt {
  const duration = Number.isFinite(duration_) ? Math.max(duration_, MIN_SECONDS) : DEFAULT_EXCERPT.duration;
  const from = Number.isFinite(start) ? Math.max(start, 0) : DEFAULT_EXCERPT.start;
  if (songLength === null) return { start: from, duration };
  const begin = from < songLength ? from : Math.max(songLength - duration, 0);
  return { start: begin, duration: Math.min(duration, songLength - begin) };
}

/** The song's real length: the audio element's duration, or null while it is not known (NaN, 0 or endless). */
export function songLength(media: HTMLMediaElement): number | null {
  return Number.isFinite(media.duration) && media.duration > 0 ? media.duration : null;
}

/** Where the audio of this option's stem is. */
export function stemUrl(songId: string, option: string, stem: Stem): string {
  const { music, guide } = stemUrls(songId, option);
  return stem === "vocals" ? guide : music;
}

/** What the page shows about the excerpt: artist, full title, start and duration. */
export function describeExcerpt(song: LabSong, excerpt: Excerpt): string {
  const start = Math.round(excerpt.start);
  const at = `${Math.floor(start / 60)}:${String(start % 60).padStart(2, "0")}`;
  return `${song.artist} - ${song.title} · from ${at} · ${Math.round(excerpt.duration)} s`;
}

/** One judgement as POST /api/v1/ratings takes it. */
export function ratingBody(song: LabSong, excerpt: Excerpt, option: string, stem: Stem, score: number): RatingBody {
  return { song_id: song.id, artist: song.artist, title: song.title, excerpt_start: excerpt.start, excerpt_duration: excerpt.duration, option, stem, score };
}

/** Keep a judgement in the ratings store; says why when it could not. */
export async function saveRating(body: RatingBody, fetchImpl: typeof fetch = fetch): Promise<Saved> {
  try {
    const res = await fetchImpl("/api/v1/ratings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (res.ok) return { ok: true };
    return { ok: false, message: (await responseDetail(res)) ?? `The rating was not saved (${res.status})` };
  } catch (error) {
    return { ok: false, message: `The rating was not saved: ${describeError(error)}` };
  }
}

/** Keep playback inside the excerpt: reaching its end goes back to its start. Returns the call that stops that. */
export function loopExcerpt(media: HTMLMediaElement, excerpt: Excerpt): () => void {
  const end = excerpt.start + excerpt.duration;
  const check = (): void => {
    if (media.currentTime >= end) media.currentTime = excerpt.start;
  };
  media.addEventListener("timeupdate", check);
  return () => media.removeEventListener("timeupdate", check);
}

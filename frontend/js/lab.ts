// The listening lab: blind A/B of separation options on one excerpt of a library song. Pure helpers; lab-page.ts wires them.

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

const NOT_YET = "not implemented";

/** The options under letters in a random order, so the listener cannot tell which is which. */
export function blindCandidates(_options: readonly string[], _random: () => number = Math.random): Candidate[] {
  throw new Error(NOT_YET);
}

/** An excerpt that lies inside the song: it starts at 0 or later and ends by the song's length (when known). */
export function clampExcerpt(_start: number, _duration: number, _songLength: number | null): Excerpt {
  throw new Error(NOT_YET);
}

/** Where the audio of this option's stem is. */
export function stemUrl(_songId: string, _option: string, _stem: Stem): string {
  throw new Error(NOT_YET);
}

/** What the page shows about the excerpt: artist, full title, start and duration. */
export function describeExcerpt(_song: LabSong, _excerpt: Excerpt): string {
  throw new Error(NOT_YET);
}

/** One judgement as POST /api/v1/ratings takes it. */
export function ratingBody(_song: LabSong, _excerpt: Excerpt, _option: string, _stem: Stem, _score: number): RatingBody {
  throw new Error(NOT_YET);
}

/** Keep a judgement in the ratings store; says why when it could not. */
export async function saveRating(_body: RatingBody, _fetchImpl: typeof fetch = fetch): Promise<Saved> {
  throw new Error(NOT_YET);
}

/** Keep playback inside the excerpt: reaching its end goes back to its start. Returns the call that stops that. */
export function loopExcerpt(_media: HTMLMediaElement, _excerpt: Excerpt): () => void {
  throw new Error(NOT_YET);
}

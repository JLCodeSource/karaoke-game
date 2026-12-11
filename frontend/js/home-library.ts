// The home page's library: catalog songs and music-folder files in one list (pure functions; home-page.ts draws it).
import { coverUrl, type SongSummary } from "./library.js";
import { artUrl, type MusicFile } from "./music.js";

/** One song of the library: in the game, in your folders, or both (an imported file is both, shown once). */
export interface LibraryItem {
  key: string;
  title: string;
  artist: string | null;
  inGame: boolean;
  inFolder: boolean;
  songId: string | null;
  fileId: number | null;
  /** The catalog's processing status; null for a file that is not in the game. */
  status: string | null;
  hasLyrics: boolean;
  /** Whether the file has a pitch trace; null when nobody knows. */
  hasPitch: boolean | null;
  cover: string | null;
  /** The file's tags hold a placeholder ("Track 01", "Unknown Artist") and no name was chosen for it. */
  nameUnknown: boolean;
  /** The file's path in its folder before the game renamed it, which Undo puts back; null when it was not renamed. */
  renamedFrom: string | null;
}

export interface Filters {
  lyrics: boolean;
  pitch: boolean;
  /** Only files whose name is unknown. */
  unknown?: boolean;
}

/** What an item says about its name until a folder file tells otherwise: nothing is unknown or renamed. */
const NAME_KNOWN = { nameUnknown: false, renamedFrom: null } as const;

function songItem(song: SongSummary): LibraryItem {
  return {
    key: `song:${song.song_id}`,
    title: song.title,
    artist: song.artist ?? null,
    inGame: true,
    inFolder: false,
    songId: song.song_id,
    fileId: null,
    status: song.status ?? null,
    hasLyrics: song.has_lyrics === true,
    hasPitch: song.difficulty ? true : null, // a rating exists only once the song has sung notes
    cover: coverUrl(song),
    ...NAME_KNOWN,
  };
}

/** Put a folder file on an item: it is in the folders, and brings its pitch, lyrics and (without a cover) its art. */
function addFile(item: LibraryItem, file: MusicFile): void {
  item.inFolder = true;
  item.fileId = Number(file.file_id);
  item.hasLyrics ||= Boolean(file.lyrics);
  item.nameUnknown = file.name_unknown === true;
  item.renamedFrom = typeof file.renamed_from === "string" ? file.renamed_from : null;
  if (item.hasPitch !== true) item.hasPitch = typeof file.has_pitch === "boolean" ? file.has_pitch : null; // a song with notes keeps its pitch
  item.cover ??= artUrl(file);
}

function fileItem(file: MusicFile): LibraryItem {
  const songId = typeof file.song_id === "string" ? file.song_id : null;
  const item: LibraryItem = {
    key: songId ? `song:${songId}` : `file:${String(file.file_id)}`,
    title: file.title,
    artist: file.artist ?? null,
    inGame: songId !== null,
    inFolder: false,
    songId,
    fileId: null,
    status: null,
    hasLyrics: false,
    hasPitch: null,
    cover: null,
    ...NAME_KNOWN,
  };
  addFile(item, file);
  return item;
}

/** Catalog songs first, then the folder files: an imported file joins its song, so no song is listed twice. */
export function mergeLibrary(songs: readonly SongSummary[], files: readonly MusicFile[]): LibraryItem[] {
  const items = new Map<string, LibraryItem>(songs.map((s) => [`song:${s.song_id}`, songItem(s)]));
  for (const file of files) {
    const joined = typeof file.song_id === "string" ? items.get(`song:${file.song_id}`) : undefined;
    if (joined) addFile(joined, file);
    else {
      const item = fileItem(file);
      items.set(item.key, item);
    }
  }
  return [...items.values()];
}

/** The items that pass every chosen filter. */
export function filterItems(items: readonly LibraryItem[], { lyrics, pitch, unknown = false }: Filters): LibraryItem[] {
  return items.filter((i) => (!lyrics || i.hasLyrics) && (!pitch || i.hasPitch === true) && (!unknown || i.nameUnknown));
}

const folded = (text: string | null): string => (text ?? "").toLocaleLowerCase().normalize("NFKD").replace(/\p{M}/gu, "");

/** The items in the chosen order: "title", "artist", or anything else for the order they came in (newest first). */
export function sortItems(items: readonly LibraryItem[], order: string): LibraryItem[] {
  const by = (a: string | null, b: string | null): number => folded(a).localeCompare(folded(b));
  if (order === "title") return [...items].sort((a, b) => by(a.title, b.title));
  if (order === "artist") return [...items].sort((a, b) => by(a.artist, b.artist) || by(a.title, b.title));
  return [...items];
}

/** Where a song stands in the processing queue. */
export type QueueState = "queued" | "processing" | "ready" | "failed";

/** The library in the three places the home page shows it: ready to sing, still in the pool of files, and the queue between. */
export interface Split {
  ready: LibraryItem[];
  pool: LibraryItem[];
  queue: LibraryItem[];
}

export function splitLibrary(items: readonly LibraryItem[]): Split {
  const split: Split = { ready: [], pool: [], queue: [] };
  for (const item of items) (!item.inGame ? split.pool : item.status === "completed" ? split.ready : split.queue).push(item);
  return split;
}

/** A song in the game: ready once completed, failed when its processing failed, being prepared while it runs, else waiting. */
export function queueState(item: LibraryItem): QueueState {
  if (item.status === "completed") return "ready";
  return item.status === "processing" || item.status === "failed" ? item.status : "queued";
}

// The home page's library: catalog songs and music-folder files in one list (pure functions; home-page.ts draws it).
import { coverUrl } from "./library.js";
import { artUrl } from "./music.js";
/** What an item says about its name until a folder file tells otherwise: nothing is unknown or renamed. */
const NAME_KNOWN = { nameUnknown: false, renamedFrom: null };
function songItem(song) {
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
function addFile(item, file) {
    item.inFolder = true;
    item.fileId = Number(file.file_id);
    item.hasLyrics ||= Boolean(file.lyrics);
    item.nameUnknown = file.name_unknown === true;
    item.renamedFrom = typeof file.renamed_from === "string" ? file.renamed_from : null;
    if (item.hasPitch !== true)
        item.hasPitch = typeof file.has_pitch === "boolean" ? file.has_pitch : null; // a song with notes keeps its pitch
    item.cover ??= artUrl(file);
}
function fileItem(file) {
    const songId = typeof file.song_id === "string" ? file.song_id : null;
    const item = {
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
export function mergeLibrary(songs, files) {
    const items = new Map(songs.map((s) => [`song:${s.song_id}`, songItem(s)]));
    for (const file of files) {
        const joined = typeof file.song_id === "string" ? items.get(`song:${file.song_id}`) : undefined;
        if (joined)
            addFile(joined, file);
        else {
            const item = fileItem(file);
            items.set(item.key, item);
        }
    }
    return [...items.values()];
}
/** The items that pass every chosen filter. */
export function filterItems(items, { lyrics, pitch, unknown = false }) {
    return items.filter((i) => (!lyrics || i.hasLyrics) && (!pitch || i.hasPitch === true) && (!unknown || i.nameUnknown));
}
export function splitLibrary(items) {
    const split = { ready: [], pool: [], queue: [] };
    for (const item of items)
        (!item.inGame ? split.pool : item.status === "completed" ? split.ready : split.queue).push(item);
    return split;
}
/** A song in the game: ready once completed, failed when its processing failed, being prepared while it runs, else waiting. */
export function queueState(item) {
    if (item.status === "completed")
        return "ready";
    return item.status === "processing" || item.status === "failed" ? item.status : "queued";
}

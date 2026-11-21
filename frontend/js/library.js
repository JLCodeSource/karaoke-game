// The song library on the player page: what to ask the server for, and how to show the answer.
// Pure functions; app.js wires them to the page. The server filters and sorts when it has the catalog; the same
// filtering is applied here too, so an older server that ignores the parameters still gives the right list.

export const SORTS = { newest: "Newest", title: "Title", artist: "Artist" };

/** Query-string parameters for GET /api/v1/songs. */
export function libraryParams({ q = "", sort = "newest" } = {}) {
  const params = new URLSearchParams();
  if (q.trim()) params.set("q", q.trim());
  params.set("sort", sort in SORTS ? sort : "newest");
  return params;
}

const fold = (text) => (text ?? "").toLocaleLowerCase().normalize("NFKD").replace(/\p{M}/gu, "");

/** Filter and sort a song list the way the server would (title or artist contains every word of q). */
export function applyLibrary(songs, { q = "", sort = "newest" } = {}) {
  const words = fold(q).split(/\s+/).filter(Boolean);
  const matches = songs.filter((s) => {
    const text = `${fold(s.title)} ${fold(s.artist)}`;
    return words.every((w) => text.includes(w));
  });
  const by = {
    newest: (a, b) => (b.created_at ?? 0) - (a.created_at ?? 0),
    title: (a, b) => fold(a.title).localeCompare(fold(b.title)),
    artist: (a, b) => fold(a.artist).localeCompare(fold(b.artist)) || fold(a.title).localeCompare(fold(b.title)),
  }[sort in SORTS ? sort : "newest"];
  return [...matches].sort(by);
}

const STATUS_TEXT = { queued: "waiting", processing: "being prepared", failed: "failed" };

/** What one row shows: label, whether it can be played, and its badges. */
export function describeSong(song) {
  const badges = [];
  if (song.has_lyrics === true) badges.push("lyrics");
  if (song.has_lyrics === false) badges.push("no lyrics");
  const playable = song.status === "completed";
  if (!playable) badges.push(STATUS_TEXT[song.status] ?? song.status);
  return { label: song.artist ? `${song.title} - ${song.artist}` : song.title, playable, badges };
}

/** Call `fn` once things have been quiet for `ms` (typing in the search box). */
export function debounce(fn, ms, { setTimer = setTimeout, clearTimer = clearTimeout } = {}) {
  let timer = null;
  return (...args) => {
    if (timer !== null) clearTimer(timer);
    timer = setTimer(() => {
      timer = null;
      fn(...args);
    }, ms);
  };
}

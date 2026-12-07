// The home page: the song library. Catalog songs and music-folder files in one list, searched together, narrowed by
// filters, with a way to send chosen folder files into processing and watch each one get ready.
import { describeError } from "./errors.js";
import { byId as $, coverImage, make } from "./dom.js";
import { filterItems, mergeLibrary, type LibraryItem, type Where } from "./home-library.js";
import { hideKeyForHost, KEY_STORE } from "./host-key.js";
import { pollStatus, listSongs, type SongStatus } from "./ingest.js";
import { debounce, libraryParams, songPage } from "./library.js";
import { importLabel, importSongs, importSummary, KeyRefusedError, listMusic, type ImportResult, type MusicFile } from "./music.js";

/** A table row that remembers the item it shows and its checkbox. */
type ItemRow = HTMLTableRowElement & { item: LibraryItem; pick: HTMLInputElement | null; state: HTMLElement; where: HTMLElement };

const STATE_WORDS: Record<string, string> = { queued: "waiting", processing: "being prepared", failed: "Failed to prepare" };

let items: LibraryItem[] = [];
/** What a row says that the catalog does not: waiting, adding, or why it could not be added. */
const notes = new Map<string, string>();
const chosen = new Set<string>();
let host = false;
let working = false;

const whereLabel = (item: LibraryItem): string =>
  item.inGame && item.inFolder ? "In the game and your folders" : item.inGame ? "In the game" : "In your folders";
const pitchLabel = (item: LibraryItem): string => (item.hasPitch === null ? "Not known" : item.hasPitch ? "Pitch" : "No pitch");
/** Only a folder file that is not in the game yet can be chosen. */
const choosable = (item: LibraryItem): boolean => item.fileId !== null && item.songId === null;

/** A song's state cell: a link to sing it once it is ready, else what is going on. */
function drawState(tr: ItemRow): void {
  const { item, state } = tr;
  const note = notes.get(item.key);
  state.replaceChildren();
  state.className = "";
  if (note) {
    state.textContent = note;
    state.className = note.startsWith("Failed") ? "none" : "";
  } else if (item.status === "completed" && item.songId) {
    const link = make("a", "", "Ready to sing");
    link.href = songPage("player", item.songId);
    state.append(link);
    state.className = "found";
  } else if (item.status) {
    state.textContent = STATE_WORDS[item.status] ?? item.status;
    state.className = item.status === "failed" ? "none" : "";
  }
  tr.where.textContent = whereLabel(item);
}

function row(item: LibraryItem): ItemRow {
  const tr = Object.assign(document.createElement("tr"), { item, pick: null as HTMLInputElement | null, state: make("td"), where: make("td") });
  const cover = make("td", "cover");
  if (item.cover) cover.append(coverImage(item.cover));
  const what = make("td");
  what.append(make("div", "", item.artist ? `${item.artist} - ${item.title}` : item.title));
  const lyrics = make("td", item.hasLyrics ? "good" : "none", item.hasLyrics ? "Lyrics" : "No lyrics");
  const pitch = make("td", item.hasPitch ? "good" : "none", pitchLabel(item));
  const choose = make("td");
  if (choosable(item) && !notes.has(item.key)) {
    const pick = document.createElement("input");
    pick.setAttribute("type", "checkbox");
    pick.setAttribute("aria-label", `Add ${item.title} to the game`);
    pick.checked = chosen.has(item.key);
    pick.onchange = () => {
      if (pick.checked) chosen.add(item.key);
      else chosen.delete(item.key);
      showChosen();
    };
    tr.pick = pick;
    choose.append(pick);
  }
  tr.append(cover, what, tr.where, lyrics, pitch, tr.state, choose);
  drawState(tr);
  return tr;
}

const itemRows = (): ItemRow[] => [...document.querySelectorAll<ItemRow>("#library-rows tr")];
const pickedRows = (): ItemRow[] => itemRows().filter((tr) => tr.pick?.checked);

/** Say how many files are chosen on the button. */
function showChosen(): void {
  const count = pickedRows().length;
  const button = $<HTMLButtonElement>("process-selected");
  button.textContent = count ? `Add ${count} selected to the game` : "Add selected to the game";
  button.disabled = working || count === 0;
}

function filters(): { where: Where; lyrics: boolean; pitch: boolean } {
  return {
    where: $<HTMLSelectElement>("where").value as Where,
    lyrics: $<HTMLInputElement>("has-lyrics").checked,
    pitch: $<HTMLInputElement>("has-pitch").checked,
  };
}

/** Draw the items that pass the filters. */
function draw(): void {
  const shown = filterItems(items, filters());
  $("library-rows").replaceChildren(...shown.map(row));
  $<HTMLInputElement>("select-all").checked = false;
  showChosen();
  const noun = `song${items.length === 1 ? "" : "s"}`;
  $("status").textContent = shown.length === items.length ? `${items.length} ${noun}` : `${shown.length} of ${items.length} ${noun}`;
}

let latest = 0;
async function refresh(): Promise<void> {
  const ask = ++latest;
  const q = $<HTMLInputElement>("search").value;
  $("status").textContent = "Reading the library…";
  try {
    const [songs, music] = await Promise.all([
      listSongs({ params: libraryParams({ q }) }),
      listMusic(q).catch(() => ({ configured: true, total: 0, files: [] as MusicFile[] })), // the catalog still lists
    ]);
    if (ask !== latest) return; // a newer search has started
    items = mergeLibrary(songs, music.files);
    $("not-set").hidden = music.configured;
    $("library-table").hidden = false;
    draw();
  } catch (err) {
    if (ask === latest) $("status").textContent = describeError(err);
  }
}

/** The status of a song being prepared, shown on its row as it changes. */
function follow(tr: ItemRow, status: SongStatus): void {
  tr.item.status = status.status;
  drawState(tr);
}

/** Add one file to the game: a refused key is thrown (every other file would meet it too), any other trouble is its result. */
async function addOne(tr: ItemRow, apiKey: string): Promise<ImportResult> {
  const { item } = tr;
  try {
    const [result] = await importSongs([Number(item.fileId)], { apiKey, host });
    return result ?? { path: item.title, status: "failed", reason: "The server gave no answer" };
  } catch (err) {
    if (err instanceof KeyRefusedError) throw err;
    return { path: item.title, status: "failed", reason: describeError(err) };
  }
}

/** Send the chosen files into processing one at a time, so each row's result shows as it comes. */
async function processChosen(): Promise<void> {
  const rows = pickedRows();
  const apiKey = $<HTMLInputElement>("import-key").value.trim();
  const results: ImportResult[] = [];
  working = true;
  showChosen();
  for (const tr of rows) notes.set(tr.item.key, "Waiting…");
  rows.forEach(drawState);
  try {
    for (const [i, tr] of rows.entries()) {
      notes.set(tr.item.key, "Adding…");
      drawState(tr);
      $("status").textContent = `Adding ${i + 1} of ${rows.length}…`;
      const result = await addOne(tr, apiKey);
      results.push(result);
      settle(tr, result);
    }
  } catch (err) {
    for (const tr of rows) if (notes.get(tr.item.key) === "Waiting…" || notes.get(tr.item.key) === "Adding…") notes.delete(tr.item.key);
    rows.forEach(drawState);
    working = false; // a refused key: the rest stay chosen for another try
    showChosen();
    $("status").textContent = describeError(err);
    return;
  }
  working = false;
  chosen.clear();
  showChosen();
  if (results.length) sessionStorage.setItem(KEY_STORE, apiKey); // the server took it: the other pages use it too
  $("status").textContent = importSummary(results);
}

/** Show what became of one file; one that is in the game now is followed until it is ready or failed. */
function settle(tr: ItemRow, result: ImportResult): void {
  const { item } = tr;
  chosen.delete(item.key);
  if (tr.pick) {
    tr.pick.checked = false;
    tr.pick.remove();
    tr.pick = null;
  }
  if (result.status === "failed" || !result.song_id) {
    notes.set(item.key, importLabel(result));
    drawState(tr);
    return;
  }
  notes.delete(item.key);
  item.songId = result.song_id;
  item.inGame = true;
  item.status = "queued";
  drawState(tr);
  void pollStatus(result.song_id, { onUpdate: (status) => follow(tr, status) }).catch((err: unknown) => {
    notes.set(item.key, `Could not check: ${describeError(err)}`);
    drawState(tr);
  });
}

const search = debounce(() => void refresh(), 250);
$("search").addEventListener("input", search);
for (const id of ["where", "has-lyrics", "has-pitch"]) $(id).addEventListener("change", draw);
$<HTMLInputElement>("import-key").value = sessionStorage.getItem(KEY_STORE) ?? "";
$("process-selected").onclick = () => void processChosen();
$<HTMLInputElement>("select-all").onchange = () => {
  const all = $<HTMLInputElement>("select-all").checked;
  for (const tr of itemRows()) {
    if (!tr.pick) continue;
    tr.pick.checked = all;
    if (all) chosen.add(tr.item.key);
    else chosen.delete(tr.item.key);
  }
  showChosen();
};
void refresh();
void hideKeyForHost($("import-key")).then((yes) => (host = yes));

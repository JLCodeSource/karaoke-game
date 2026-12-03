// The "Your music" page: what is in the music folder and what each file already has.
import { isHost } from "./account.js";
import { KEY_STORE } from "./host-key.js";
import { byId as $ } from "./dom.js";
import {
  artUrl,
  describeFile,
  enrichFile,
  formatDuration,
  foundLyricsLabel,
  importLabel,
  importSongs,
  importSummary,
  listMusic,
  lyricsLabel,
  needsLookup,
  KeyRefusedError,
  type ImportResult,
  type MusicFile,
} from "./music.js";

/** The cells of a row that the page changes after drawing it. */
interface RowCells {
  cover: HTMLElement;
  lyrics: HTMLElement;
  action: HTMLElement;
  chosen: HTMLElement;
}

/** A table row that remembers the file it shows, its cells and the checkbox that chooses it. */
type FileRow = HTMLTableRowElement & { file: MusicFile; pick: HTMLInputElement; parts: RowCells };

/** A small cover image: decoration (the song is named beside it), fetched only when it scrolls into view. */
function coverImage(src: string, title = ""): HTMLImageElement {
  const img = document.createElement("img");
  img.src = src;
  img.alt = "";
  img.loading = "lazy";
  if (title) img.title = title;
  return img;
}

function row(file: MusicFile): FileRow {
  const pick = document.createElement("input");
  pick.setAttribute("type", "checkbox");
  pick.setAttribute("aria-label", `Import ${describeFile(file)}`);
  pick.checked = false;
  pick.onchange = showChosen;
  const tr = Object.assign(document.createElement("tr"), { file, pick, parts: {} as RowCells });
  const cover = document.createElement("td");
  cover.className = "cover";
  const url = artUrl(file);
  if (url) cover.append(coverImage(url));
  const what = document.createElement("td");
  const name = document.createElement("div");
  name.textContent = describeFile(file);
  const where = document.createElement("div");
  where.className = "hint";
  where.textContent = file.album ? `${file.album} · ${file.path}` : file.path;
  what.append(name, where);
  const length = document.createElement("td");
  length.textContent = formatDuration(file.duration);
  const lyrics = document.createElement("td");
  lyrics.textContent = lyricsLabel(file);
  lyrics.className = file.lyrics === "synced" ? "good" : file.lyrics ? "some" : "none";
  const action = document.createElement("td");
  if (needsLookup(file)) {
    const button = document.createElement("button");
    button.textContent = "Find missing";
    button.title = file.art_from ? "Look for timed lyrics online" : "Look for timed lyrics and cover art online";
    button.onclick = () => lookUp(tr);
    action.append(button);
    tr.dataset.lookup = "1";
  }
  const chosen = document.createElement("td");
  chosen.append(pick);
  tr.parts = { cover, lyrics, action, chosen };
  tr.append(cover, what, length, lyrics, action, chosen);
  return tr;
}

/** Ask the server to fill this file's gaps and show what came back in its row. */
async function lookUp(tr: FileRow): Promise<void> {
  const { file, parts } = tr;
  const { cover, lyrics, action } = parts;
  const button = tr.querySelector("button");
  if (button) {
    button.disabled = true;
    button.textContent = "Looking…";
  }
  try {
    const result = await enrichFile(file.path);
    const words = foundLyricsLabel(result);
    if (words) {
      lyrics.textContent = words;
      lyrics.className = result.lyrics?.fit === "synced" ? "found" : "some";
      if (result.lyrics?.preview.length) lyrics.title = result.lyrics.preview.join(" / ");
    }
    if (result.art) {
      cover.replaceChildren(coverImage(result.art.url, `Cover from ${result.art.source}`));
      cover.classList.add("found");
    }
    const missed = result.looked_for.filter((what) => (what === "lyrics" ? !words : !result.art));
    action.textContent = missed.length ? `No ${missed.join(" or ")} found` : "Found";
    action.className = missed.length ? "none" : "found";
  } catch (err) {
    action.textContent = err instanceof Error ? err.message : String(err);
    action.className = "none";
  }
  delete tr.dataset.lookup;
}

/** Look up every listed file that is missing something, one at a time (MusicBrainz allows one request a second). */
async function lookUpAll(): Promise<void> {
  const rows = [...document.querySelectorAll<FileRow>("#music-rows tr[data-lookup]")];
  const findAll = $<HTMLButtonElement>("find-all");
  findAll.disabled = true;
  for (const [i, tr] of rows.entries()) {
    $("status").textContent = `Looking up ${i + 1} of ${rows.length}…`;
    await lookUp(tr);
  }
  $("status").textContent = `Looked up ${rows.length} file${rows.length === 1 ? "" : "s"}.`;
  findAll.disabled = false;
}

const fileRows = (): FileRow[] => [...document.querySelectorAll<FileRow>("#music-rows tr")];
/** The rows still waiting to be imported: a row that has its result has no checkbox any more. */
const importable = (): FileRow[] => fileRows().filter((tr) => !tr.dataset.imported);
let importing = false;

/** Say how many songs are chosen on the Import button. */
function showChosen(): void {
  const count = importable().filter((tr) => tr.pick.checked).length;
  const button = $<HTMLButtonElement>("import-selected");
  button.textContent = count ? `Import ${count} selected` : "Import selected";
  button.disabled = importing || count === 0;
}

/** Put a song's result where its checkbox was. */
function showImported(tr: FileRow, result: ImportResult): void {
  const cell = tr.parts.chosen;
  cell.textContent = importLabel(result);
  cell.className = result.status === "failed" ? "none" : "found";
  tr.dataset.imported = "1";
  tr.pick.checked = false;
}

/** Import one song; a missing or refused key is thrown (KeyRefusedError), any other trouble is that song's result. */
async function importOne(file: MusicFile, apiKey: string): Promise<ImportResult> {
  try {
    return (await importSongs([file.path], { apiKey, host }))[0] ?? { path: file.path, status: "failed", reason: "The server gave no answer" };
  } catch (err) {
    if (err instanceof KeyRefusedError) throw err; // every other song would meet the same answer
    return { path: file.path, status: "failed", reason: err instanceof Error ? err.message : String(err) };
  }
}

/** Import the chosen songs one at a time, so each one's result shows as it comes. */
async function importChosen(): Promise<void> {
  const chosen = importable().filter((tr) => tr.pick.checked);
  const results: ImportResult[] = [];
  const apiKey = $<HTMLInputElement>("import-key").value.trim();
  importing = true;
  showChosen();
  try {
    for (const [i, tr] of chosen.entries()) {
      $("status").textContent = `Importing ${i + 1} of ${chosen.length}…`;
      const result = await importOne(tr.file, apiKey);
      results.push(result);
      showImported(tr, result);
    }
  } catch (err) {
    importing = false; // a refused key: stop, and leave the rest chosen for another try
    showChosen();
    $("status").textContent = err instanceof Error ? err.message : String(err);
    return;
  }
  importing = false;
  $<HTMLInputElement>("select-all").checked = false;
  showChosen();
  if (results.length) sessionStorage.setItem(KEY_STORE, apiKey); // the server took it: the player's word-timing box uses it too
  $("status").textContent = importSummary(results);
}

/** A signed-in host imports on their session: no key to type. */
let host = false;

let latest = 0;
async function refresh(): Promise<void> {
  const ask = ++latest;
  $("status").textContent = "Reading the folder…";
  try {
    const listing = await listMusic($<HTMLInputElement>("filter").value);
    if (ask !== latest) return; // a newer search has started
    $("not-set").hidden = listing.configured;
    $("music-table").hidden = !listing.configured;
    $("music-rows").replaceChildren(...listing.files.map(row));
    $<HTMLInputElement>("select-all").checked = false;
    showChosen();
    $("find-all").hidden = !listing.files.some(needsLookup);
    $("status").textContent = !listing.configured
      ? ""
      : listing.total > listing.files.length
        ? `Showing ${listing.files.length} of ${listing.total} files - narrow it down with the search.`
        : `${listing.total} file${listing.total === 1 ? "" : "s"}`;
  } catch (err) {
    if (ask === latest) $("status").textContent = err instanceof Error ? err.message : String(err);
  }
}

let timer: ReturnType<typeof setTimeout> | undefined;
$("filter").addEventListener("input", () => {
  clearTimeout(timer);
  timer = setTimeout(() => void refresh(), 250);
});
$("find-all").onclick = () => void lookUpAll();
$<HTMLInputElement>("import-key").value = sessionStorage.getItem(KEY_STORE) ?? "";
$("import-selected").onclick = () => void importChosen();
$<HTMLInputElement>("select-all").onchange = () => {
  for (const tr of importable()) tr.pick.checked = $<HTMLInputElement>("select-all").checked;
  showChosen();
};
void refresh();
void isHost().then((yes) => {
  host = yes;
  $("import-key").hidden = yes;
});

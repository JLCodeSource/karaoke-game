// The "Your music" page: what is in the music folder and what each file already has.
import { describeError } from "./errors.js";
import { hideKeyForHost, KEY_STORE } from "./host-key.js";
import { byId as $ } from "./dom.js";
import {
  addFolder,
  artUrl,
  browseFolders,
  describeFile,
  enrichFile,
  folderLabel,
  formatDuration,
  foundLyricsLabel,
  importLabel,
  importSongs,
  importSummary,
  listFolders,
  listMusic,
  lyricsLabel,
  needsLookup,
  removeFolder,
  scanLabel,
  scanStatus,
  startScan,
  KeyRefusedError,
  type Browsing,
  type ImportResult,
  type MusicFile,
  type MusicFolder,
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

/** A new element with a class and text, either left out when empty. */
function make<K extends keyof HTMLElementTagNameMap>(tag: K, className = "", text = ""): HTMLElementTagNameMap[K] {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text) el.textContent = text;
  return el;
}

function row(file: MusicFile): FileRow {
  const pick = document.createElement("input");
  pick.setAttribute("type", "checkbox");
  pick.setAttribute("aria-label", `Import ${describeFile(file)}`);
  pick.checked = false;
  pick.onchange = showChosen;
  const tr = Object.assign(document.createElement("tr"), { file, pick, parts: {} as RowCells });
  const cover = make("td", "cover");
  const url = artUrl(file);
  if (url) cover.append(coverImage(url));
  const what = make("td");
  what.append(make("div", "", describeFile(file)), make("div", "hint", file.album ? `${file.album} · ${file.path}` : file.path));
  const length = make("td", "", formatDuration(file.duration));
  const lyrics = make("td", file.lyrics === "synced" ? "good" : file.lyrics ? "some" : "none", lyricsLabel(file));
  const action = make("td");
  if (needsLookup(file)) {
    const button = make("button", "", "Find missing");
    button.title = file.art_from ? "Look for timed lyrics online" : "Look for timed lyrics and cover art online";
    button.onclick = () => lookUp(tr);
    action.append(button);
    tr.dataset.lookup = "1";
  }
  const chosen = make("td");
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
    action.textContent = describeError(err);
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
    return (await importSongs([Number(file.file_id)], { apiKey, host }))[0] ?? { path: file.path, status: "failed", reason: "The server gave no answer" };
  } catch (err) {
    if (err instanceof KeyRefusedError) throw err; // every other song would meet the same answer
    return { path: file.path, status: "failed", reason: describeError(err) };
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
    $("status").textContent = describeError(err);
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
    if (ask === latest) $("status").textContent = describeError(err);
  }
}

// Folders ---------------------------------------------------------------------------------------------------------------

const SCAN_POLL_MS = 1000;
let folderList: MusicFolder[] = [];
let browsing: Browsing | null = null;
const folderStatus = (text: string): void => void ($("folder-status").textContent = text);

/** One folder: what it holds in words, and (for a host) buttons to scan it again or forget it. */
function folderRow(folder: MusicFolder): HTMLElement {
  const li = make("li");
  li.append(make("span", "", folderLabel(folder)));
  if (host) {
    const rescan = make("button", "", "Rescan");
    rescan.title = "Look through this folder again for new, changed and removed files";
    rescan.onclick = () => void beginScan(folder.folder_id);
    const remove = make("button", "", "Remove");
    remove.title = "Forget this folder and its list of files; your files are not touched";
    remove.onclick = () => void forgetFolder(folder);
    li.append(rescan, remove);
  }
  return li;
}

function drawFolders(): void {
  $("folder-list").replaceChildren(...folderList.map(folderRow));
  $("folder-tools").hidden = !host;
}

async function loadFolders(): Promise<void> {
  try {
    folderList = (await listFolders()).folders ?? [];
    drawFolders();
  } catch (err) {
    folderStatus(describeError(err));
  }
}

async function forgetFolder(folder: MusicFolder): Promise<void> {
  try {
    await removeFolder(folder.folder_id);
  } catch (err) {
    folderStatus(describeError(err));
    return;
  }
  folderStatus(`Removed ${folder.label}; your files are not touched.`);
  await Promise.all([loadFolders(), refresh()]);
}

/** Show a scan's progress, check on it again soon while it runs, and show what it found when it is done. */
function followScan(job: Awaited<ReturnType<typeof startScan>>): void {
  folderStatus(scanLabel(job));
  if (job.state === "running") {
    setTimeout(() => void pollScan(job.job_id), SCAN_POLL_MS);
    return;
  }
  void loadFolders();
  void refresh();
}

async function pollScan(jobId: string): Promise<void> {
  try {
    followScan(await scanStatus(jobId));
  } catch (err) {
    folderStatus(describeError(err));
  }
}

async function beginScan(folderId?: number): Promise<void> {
  try {
    followScan(await startScan(folderId));
  } catch (err) {
    folderStatus(describeError(err));
  }
}

async function browseTo(path?: string): Promise<void> {
  try {
    browsing = await browseFolders(path);
  } catch (err) {
    folderStatus(describeError(err));
    return;
  }
  const here = browsing;
  $("browse-path").textContent = here.path;
  $("browse-up").hidden = here.parent === null;
  $("browse-list").replaceChildren(
    ...here.folders.map((sub) => {
      const li = make("li");
      const open = make("button", "", sub.name);
      open.onclick = () => void browseTo(sub.path);
      li.append(open);
      return li;
    }),
  );
}

async function addBrowsed(): Promise<void> {
  if (!browsing) return;
  try {
    const added = await addFolder(browsing.path);
    $("browser").hidden = true;
    folderStatus(`Added ${added.label}.`);
    await beginScan(added.folder_id);
  } catch (err) {
    folderStatus(describeError(err));
  }
}

$("browser").hidden = true;
$("add-folder").onclick = () => {
  $("browser").hidden = false;
  void browseTo();
};
/** Go up one folder; the music root is browsed with no path. */
function browseUp(): void {
  const parent = browsing?.parent;
  if (parent === null || parent === undefined) return;
  void browseTo(parent === "." ? undefined : parent);
}

$("browse-up").onclick = browseUp;
$("browse-add").onclick = () => void addBrowsed();
$("browse-close").onclick = () => void ($("browser").hidden = true);
$("rescan-all").onclick = () => void beginScan();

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
void loadFolders();
void hideKeyForHost($("import-key")).then((yes) => {
  host = yes;
  drawFolders();
});

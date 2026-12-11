// The home page: the song library. Catalog songs and music-folder files in one list, searched together, narrowed by
// filters, with a way to send chosen folder files into processing and watch each one get ready.
import { describeError } from "./errors.js";
import { byId as $, coverImage, make, makeButton } from "./dom.js";
import { followFindMissing } from "./find-missing.js";
import { filterItems, mergeLibrary, queueState, sortItems, splitLibrary, type LibraryItem, type QueueState, type Filters, type Split } from "./home-library.js";
import { describeDifficulty, stars } from "./difficulty.js";
import { whoAmI } from "./account.js";
import { showFolders } from "./home-folders.js";
import { nameControls } from "./home-names.js";
import { changeSong, explainStatus, fetchStatus, listAllSongs } from "./ingest.js";
import { debounce, libraryParams, songPage } from "./library.js";
import { createQueueClient, describeQueueError, parseSingers } from "./queue.js";
import {
  importLabel,
  importOneSong,
  importSummary,
  showImportFailure,
  listAllMusic,
  lookupLyrics,
  runLookup,
  type ImportResult,
  type LookupTotals,
  type MusicFile,
} from "./music.js";

/** A table row that remembers the item it shows and its checkbox; `drawn` is what it was drawn from. */
type ItemRow = HTMLTableRowElement & { item: LibraryItem; pick: HTMLInputElement | null; state: HTMLElement; drawn: string };

/** What a row says while its file has not been sent yet, or is being sent. */
const PENDING = new Set(["Waiting…", "Adding…"]);
/** A queued song's place, in words. */
const PROCESSING_WORDS: Record<QueueState, string> = { queued: "waiting in line", processing: "being prepared", ready: "ready to sing", failed: "failed" };
/** How long to wait before asking the server how the queue is getting on. */
const PROCESSING_POLL_MS = 3000;

type View = "ready" | "pool";
const VIEWS: readonly View[] = ["ready", "pool"];
const TAB_WORDS: Record<View, string> = { ready: "Ready to sing", pool: "Your music, not yet processed" };

let items: LibraryItem[] = [];
/** What a row says that the catalog does not: waiting, adding, or why it could not be added. */
const notes = new Map<string, string>();
const chosen = new Set<string>();
/** Why each failed song failed, once the server has said. */
const reasons = new Map<string, string>();
let view: View = "ready";
let viewPicked = false;
let host = false;
/** The signed-in player's name, who sings what they queue; a guest's turns are open to anyone. */
let myName: string | null = null;
const queueClient = createQueueClient();
let working = false;
let pollTimer: ReturnType<typeof setTimeout> | undefined;

/** The line under the tabs that tells what just happened. */
const say = (words: string): void => void ($("status").textContent = words);
const pitchLabel = (item: LibraryItem): string => (item.hasPitch === null ? "Not known" : item.hasPitch ? "Pitch" : "No pitch");
/** Only a folder file that is not in the game yet can be chosen. */
const choosable = (item: LibraryItem): boolean => item.fileId !== null && item.songId === null;
const titleOf = (item: LibraryItem): string => (item.artist ? `${item.artist} - ${item.title}` : item.title);

/** A song's state cell: a link to sing it once it is ready, else what is going on with its file. */
function drawState(tr: ItemRow): void {
  const { item, state } = tr;
  const note = notes.get(item.key);
  state.replaceChildren();
  state.className = "";
  if (note) {
    state.textContent = note;
    state.className = note.startsWith("Failed") ? "none" : "";
  } else if (item.status === "completed" && item.songId) {
    const link = make("a", "", "Sing now");
    link.href = songPage("player", item.songId);
    const songId = item.songId;
    state.append(link, makeButton("Add to queue", `Add ${item.title} to the queue`, () => void addToQueue(songId, item.title)));
    state.className = "found";
  }
}

/** Who the next turn added is for: the singers named beside the queue, else whoever is signed in, else anyone. */
function turnSingers(): string[] {
  const named = parseSingers($<HTMLInputElement>("tonight-singer").value);
  if (named.length) return named;
  return myName ? [myName] : [];
}

/** Put a ready song in the night's queue, for the singers named beside it, else for whoever is signed in. */
async function addToQueue(songId: string, title: string): Promise<void> {
  try {
    await queueClient.add(songId, turnSingers(), { fair: $<HTMLInputElement>("tonight-fair").checked });
    say(`Added ${title} to the queue.`);
  } catch (err) {
    say(describeQueueError(err));
  }
}

/** Remember whether a folder file is chosen, so a redraw ticks it again. */
const keepChoice = (key: string, picked: boolean): void => void (picked ? chosen.add(key) : chosen.delete(key));

/** The checkbox that chooses a folder file for the game, named for the song. */
function pickBox(item: LibraryItem): HTMLInputElement {
  const pick = document.createElement("input");
  pick.setAttribute("type", "checkbox");
  pick.setAttribute("aria-label", `Add ${item.title} to the game`);
  pick.checked = chosen.has(item.key);
  pick.onchange = () => {
    keepChoice(item.key, pick.checked);
    showChosen();
  };
  return pick;
}

/** A name was kept or a rename undone: read the library again, then say what happened. */
async function namedWith(words: string): Promise<void> {
  await refresh(true);
  say(words);
}

/** All that a row shows: while this stays the same, so does the row. */
const drawnFrom = (item: LibraryItem): string => JSON.stringify([view, host, notes.get(item.key), item]);

function row(item: LibraryItem): ItemRow {
  const tr = Object.assign(document.createElement("tr"), { item, pick: null as HTMLInputElement | null, state: make("td"), drawn: drawnFrom(item) });
  const cover = make("td", "cover");
  if (item.cover) cover.append(coverImage(item.cover));
  const what = make("td");
  what.append(make("div", "", titleOf(item)));
  const starText = stars(item.difficulty);
  if (starText) {
    const rating = make("span", "stars", starText);
    rating.title = describeDifficulty(item.difficulty);
    rating.setAttribute("aria-label", rating.title);
    what.append(rating);
  }
  const naming = host ? nameControls(item, { done: namedWith, failed: (err) => showImportFailure($("status"), err) }) : null;
  if (naming) what.append(naming);
  const lyrics = make("td", item.hasLyrics ? "good" : "none", item.hasLyrics ? "Lyrics" : "No lyrics");
  const pitch = make("td", item.hasPitch ? "good" : "none", pitchLabel(item));
  tr.append(cover, what, lyrics, pitch, tr.state);
  if (view === "pool") {
    const choose = make("td");
    if (choosable(item) && !notes.has(item.key)) {
      tr.pick = pickBox(item);
      choose.append(tr.pick);
    }
    tr.append(choose);
  }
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

function filters(): Filters {
  return { lyrics: $<HTMLInputElement>("has-lyrics").checked, pitch: $<HTMLInputElement>("has-pitch").checked, unknown: $<HTMLInputElement>("name-unknown").checked };
}

/** "4 songs", or "1 of 4 songs" when the filters hide some. */
function countLabel(shown: number, all: number): string {
  const noun = `song${all === 1 ? "" : "s"}`;
  return shown === all ? `${all} ${noun}` : `${shown} of ${all} ${noun}`;
}

/** Each tab says how many songs are in its view; the one you are in is selected and the only one a Tab key stops at. */
function drawTabs(split: Split): void {
  for (const name of VIEWS) {
    const tab = $(`tab-${name}`);
    tab.textContent = `${TAB_WORDS[name]} (${split[name].length})`;
    tab.setAttribute("aria-selected", String(name === view));
    tab.setAttribute("tabindex", name === view ? "0" : "-1");
  }
  $("view-panel").setAttribute("aria-labelledby", `tab-${view}`);
  $("pick-head").hidden = view !== "pool";
}

/** Show a view: a tab was pressed (or its arrow key), so the choice sticks over later reads. */
function showView(name: View, focus = false): void {
  view = name;
  viewPicked = true;
  draw();
  if (focus) $(`tab-${name}`).focus();
}

/** The game songs that are not ready yet. */
const processingOf = (): LibraryItem[] => splitLibrary(items).queue;

/** Why a failed song failed, asked once; the queue is drawn again when the server has answered. */
async function explainFailure(item: LibraryItem): Promise<void> {
  if (!item.songId || reasons.has(item.songId)) return;
  reasons.set(item.songId, "");
  try {
    reasons.set(item.songId, explainStatus(await fetchStatus(item.songId)));
  } catch (err) {
    reasons.set(item.songId, describeError(err));
  }
  drawProcessing(processingOf());
}

/** Try a failed song again, from its original; the queue is read again to show it waiting. */
async function retry(item: LibraryItem): Promise<void> {
  if (!item.songId) return;
  try {
    await changeSong(item.songId, "retry");
    reasons.delete(item.songId);
    say(`${item.title} is queued again: it can be sung once it is ready.`);
    await refresh(true);
  } catch (err) {
    say(describeError(err));
  }
}

/** The processing queue: every game song that is not ready yet, from the songs' own statuses, so it is the same on every device. */
function drawProcessing(queue: readonly LibraryItem[]): void {
  $("queue").hidden = queue.length === 0;
  $("queue-title").textContent = `Processing queue (${queue.length})`;
  $("queue-list").replaceChildren(
    ...queue.map((item) => {
      const li = document.createElement("li");
      const state = queueState(item);
      li.append(make("span", state === "failed" ? "none" : "", `${titleOf(item)}: ${PROCESSING_WORDS[state]}`));
      if (state === "failed") {
        void explainFailure(item);
        const why = reasons.get(item.songId ?? "");
        if (why) li.append(make("span", "song-why", why));
        li.append(makeButton("Try again", `Try ${item.title} again`, () => void retry(item)));
      }
      return li;
    }),
  );
}

/** While a song is waiting or being prepared, ask the server again soon, so it moves to Ready to sing without a reload. */
function followProcessing(queue: readonly LibraryItem[]): void {
  clearTimeout(pollTimer);
  pollTimer = queue.some((item) => queueState(item) !== "failed") ? setTimeout(() => void refresh(true), PROCESSING_POLL_MS) : undefined;
}

/**
 * Put the songs in the table, only when they differ from what is there: a new element takes the keyboard's focus with
 * it, so a Space meant to tick a song would be lost. A ticked box that had the focus gets it back.
 */
function drawRows(shown: readonly LibraryItem[]): void {
  const before = itemRows();
  if (before.length === shown.length && shown.every((item, i) => before[i]?.drawn === drawnFrom(item))) return;
  const focused = before.find((tr) => tr.pick !== null && tr.pick === document.activeElement)?.item.key;
  const rows = shown.map(row);
  $("library-rows").replaceChildren(...rows);
  rows.find((tr) => tr.item.key === focused)?.pick?.focus();
  $<HTMLInputElement>("select-all").checked = false;
}

/** Draw the queue and the chosen view with the filters applied. */
function draw(): void {
  const split = splitLibrary(items);
  drawTabs(split);
  drawProcessing(split.queue);
  followProcessing(split.queue);
  const shown = sortItems(filterItems(split[view], filters()), $<HTMLSelectElement>("library-sort").value);
  drawRows(shown);
  showChosen();
  say(countLabel(shown.length, split[view].length));
}

let latest = 0;
/** Read the catalog and the folders again; `quietly` (the queue following itself) leaves the status line alone until it draws. */
async function refresh(quietly = false): Promise<void> {
  const ask = ++latest;
  const q = $<HTMLInputElement>("search").value;
  if (!quietly) say("Reading the library…");
  try {
    const [songs, music] = await Promise.all([
      listAllSongs({ params: libraryParams({ q }) }),
      listAllMusic(q).catch(() => ({ configured: true, total: 0, files: [] as MusicFile[] })), // the catalog still lists
    ]);
    if (ask !== latest) return; // a newer search has started
    items = mergeLibrary(songs, music.files);
    if (!viewPicked) {
      const split = splitLibrary(items); // a first visit with nothing ready yet opens on the files to choose from
      view = split.ready.length || !split.pool.length ? "ready" : "pool";
    }
    $("not-set").hidden = music.configured;
    $("library-table").hidden = false;
    draw();
  } catch (err) {
    if (ask === latest) {
      say(describeError(err));
      if (quietly) followProcessing(processingOf()); // a failed read is not the end of the wait
    }
  }
}

/** Send the chosen files into processing one at a time, so each row's result shows as it comes. */
async function processChosen(): Promise<void> {
  const rows = pickedRows();
  const results: ImportResult[] = [];
  working = true;
  showChosen();
  for (const tr of rows) notes.set(tr.item.key, "Waiting…");
  rows.forEach(drawState);
  try {
    for (const [i, tr] of rows.entries()) {
      notes.set(tr.item.key, "Adding…");
      drawState(tr);
      say(`Adding ${i + 1} of ${rows.length}…`);
      const result = await importOneSong(Number(tr.item.fileId), tr.item.title, { host });
      results.push(result);
      settle(tr, result);
    }
  } catch (err) {
    for (const tr of rows) if (PENDING.has(notes.get(tr.item.key) ?? "")) notes.delete(tr.item.key); // not tried: back to chosen
    rows.forEach(drawState);
    working = false; // no host session: the rest stay chosen for another try
    showChosen();
    showImportFailure($("status"), err);
    return;
  }
  working = false;
  chosen.clear();
  showChosen();
  await refresh(true); // the queue is the server's: the songs just added are in it now
  say(importSummary(results));
}

/** Show what became of one file: one that is in the game now leaves the pool for the queue, which the next read shows. */
function settle(tr: ItemRow, result: ImportResult): void {
  const { item } = tr;
  chosen.delete(item.key);
  tr.drawn = ""; // its box and state are changed here, so the next read draws it afresh
  if (tr.pick) {
    tr.pick.checked = false;
    tr.pick.remove();
    tr.pick = null;
  }
  if (result.status === "failed" || !result.song_id) notes.set(item.key, importLabel(result));
  else notes.delete(item.key);
  drawState(tr);
}

/** Files asked about in one lookup request: each waits its turn at LRCLIB's pace, so a short batch keeps Stop quick. */
const LOOKUP_BATCH = 20;

/** The running totals, or the run's last word. */
const lookupSums = (t: LookupTotals): string =>
  `Checked ${t.checked}, found ${t.found}${t.failed ? `, ${t.failed} failed` : ""}${t.remaining ? `, ${t.remaining} left` : ""}`;

function lookupWords(totals: LookupTotals): string {
  const sums = `${lookupSums(totals)}.`;
  if (totals.ended === "stopped") return `Stopped. ${sums}`;
  if (totals.ended === "failures") return `Stopped: LRCLIB could not be asked about ${totals.failed} files. ${sums}`;
  if (totals.ended === "stalled") return `Stopped: nothing more could be checked. ${sums}`;
  return `Done. ${sums}`;
}

let stopLookup = false;
/** Ask LRCLIB for lyrics until nothing is left or Stop is pressed, then read the folder files again so the badges update. */
async function findLyrics(): Promise<void> {
  const find = $<HTMLButtonElement>("find-lyrics");
  const stop = $("stop-lookup");
  const progress = (words: string): void => void ($("lookup-status").textContent = words);
  stopLookup = false;
  find.disabled = true;
  stop.hidden = false;
  progress("Asking LRCLIB…");
  try {
    const totals = await runLookup(() => lookupLyrics({ limit: LOOKUP_BATCH }, { host: true }), {
      stopped: () => stopLookup,
      onProgress: (so) => progress(`${lookupSums(so)}…`),
    });
    progress(lookupWords(totals));
  } catch (err) {
    progress(describeError(err)); // including "Online lookups are switched off (ENRICH_ONLINE=0)"
  }
  find.disabled = false;
  stop.hidden = true;
  await refresh(); // files that got lyrics now count for the filter and show their badge
}

const search = debounce(() => void refresh(), 250);
$("search").addEventListener("input", search);
for (const id of ["has-lyrics", "has-pitch", "name-unknown", "library-sort"]) $(id).addEventListener("change", draw);
VIEWS.forEach((name, i) => {
  const tab = $(`tab-${name}`);
  tab.onclick = () => showView(name);
  tab.addEventListener("keydown", (event) => {
    const to = { ArrowRight: VIEWS[(i + 1) % VIEWS.length], ArrowLeft: VIEWS[(i + VIEWS.length - 1) % VIEWS.length], Home: VIEWS[0], End: VIEWS[VIEWS.length - 1] }[event.key];
    if (!to) return;
    event.preventDefault();
    showView(to, true);
  });
});
$("find-lyrics").onclick = () => void findLyrics();
$("stop-lookup").onclick = () => {
  stopLookup = true;
  $("lookup-status").textContent = "Stopping after this batch…";
};
$("process-selected").onclick = () => void processChosen();
$<HTMLInputElement>("select-all").onchange = () => {
  const all = $<HTMLInputElement>("select-all").checked;
  for (const tr of itemRows()) {
    if (!tr.pick) continue;
    tr.pick.checked = all;
    keepChoice(tr.item.key, all);
  }
  showChosen();
};
void refresh();
const findMissing = followFindMissing(() => void refresh(true)); // what it found shows on the rows
showFolders(() => void refresh(true));
void whoAmI().then((me) => {
  const yes = me?.host === true;
  myName = me?.name ?? null;
  host = yes;
  findMissing.setHost(yes);
  $("lookup-bar").hidden = !yes; // looking lyrics up is the host's
  if (yes && items.length) draw(); // and so is naming songs: the rows read before the session was known get their controls
});

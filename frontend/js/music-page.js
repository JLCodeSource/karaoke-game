// The "Your music" page: what is in the music folder and what each file already has.
import { artUrl, describeFile, enrichFile, formatDuration, foundLyricsLabel, listMusic, lyricsLabel, needsLookup } from "./music.js";

const $ = (id) => document.getElementById(id);

function row(file) {
  const tr = document.createElement("tr");
  tr.file = file;
  const cover = document.createElement("td");
  cover.className = "cover";
  const url = artUrl(file);
  if (url) {
    const img = document.createElement("img");
    img.src = url;
    img.alt = "";
    img.loading = "lazy";
    cover.append(img);
  }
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
    button.onclick = () => lookUp(tr, file);
    action.append(button);
    tr.dataset.lookup = "1";
  }
  tr.append(cover, what, length, lyrics, action);
  return tr;
}

/** Ask the server to fill this file's gaps and show what came back in its row. */
async function lookUp(tr, file) {
  const button = tr.querySelector("button");
  if (button) {
    button.disabled = true;
    button.textContent = "Looking…";
  }
  const [cover, , , lyrics, action] = tr.children;
  try {
    const result = await enrichFile(file.path);
    const words = foundLyricsLabel(result);
    if (words) {
      lyrics.textContent = words;
      lyrics.className = result.lyrics.fit === "synced" ? "found" : "some";
      if (result.lyrics.preview.length) lyrics.title = result.lyrics.preview.join(" / ");
    }
    if (result.art) {
      const img = document.createElement("img");
      img.src = result.art.url;
      img.alt = "";
      img.title = `Cover from ${result.art.source}`;
      cover.replaceChildren(img);
      cover.classList.add("found");
    }
    const missed = result.looked_for.filter((what) => (what === "lyrics" ? !words : !result.art));
    action.textContent = missed.length ? `No ${missed.join(" or ")} found` : "Found";
    action.className = missed.length ? "none" : "found";
  } catch (err) {
    action.textContent = err.message;
    action.className = "none";
  }
  delete tr.dataset.lookup;
}

/** Look up every listed file that is missing something, one at a time (MusicBrainz allows one request a second). */
async function lookUpAll() {
  const rows = [...document.querySelectorAll("#music-rows tr[data-lookup]")];
  $("find-all").disabled = true;
  for (const [i, tr] of rows.entries()) {
    $("status").textContent = `Looking up ${i + 1} of ${rows.length}…`;
    await lookUp(tr, tr.file);
  }
  $("status").textContent = `Looked up ${rows.length} file${rows.length === 1 ? "" : "s"}.`;
  $("find-all").disabled = false;
}

let latest = 0;
async function refresh() {
  const ask = ++latest;
  $("status").textContent = "Reading the folder…";
  try {
    const listing = await listMusic($("filter").value);
    if (ask !== latest) return; // a newer search has started
    $("not-set").hidden = listing.configured;
    $("music-table").hidden = !listing.configured;
    $("music-rows").replaceChildren(...listing.files.map(row));
    $("find-all").hidden = !listing.files.some(needsLookup);
    $("status").textContent = !listing.configured
      ? ""
      : listing.total > listing.files.length
        ? `Showing ${listing.files.length} of ${listing.total} files - narrow it down with the search.`
        : `${listing.total} file${listing.total === 1 ? "" : "s"}`;
  } catch (err) {
    if (ask === latest) $("status").textContent = err.message;
  }
}

let timer = null;
$("filter").addEventListener("input", () => {
  clearTimeout(timer);
  timer = setTimeout(refresh, 250);
});
$("find-all").onclick = lookUpAll;
refresh();

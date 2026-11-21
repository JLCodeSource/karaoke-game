// The "Your music" page: what is in the music folder and what each file already has.
import { artUrl, describeFile, formatDuration, listMusic, lyricsLabel } from "./music.js";

const $ = (id) => document.getElementById(id);

function row(file) {
  const tr = document.createElement("tr");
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
  tr.append(cover, what, length, lyrics);
  return tr;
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
refresh();

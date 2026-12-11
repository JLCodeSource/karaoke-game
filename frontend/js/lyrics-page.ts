// The lyrics page: a host corrects a song's lyric lines (their words and start times); the player sings the saved ones.
import { describeError } from "./errors.js";
import { isHost } from "./account.js";
import { byId as $ } from "./dom.js";
import { songPage } from "./library.js";

/** A lyric line as the server keeps it. */
interface Line {
  text: string;
  start: number;
  duration: number;
}

/** The song's own lines and a host's corrected copy (or null). */
interface Versions {
  original: Line[];
  edited: Line[] | null;
}

const songId = new URLSearchParams(location.search).get("id");
const linesUrl = `/api/v1/songs/${encodeURIComponent(songId ?? "")}/lyric-lines`;
let host = false;

/** A field of a line's row: editable only by a host. */
function field(className: string, value: string, label: string): HTMLInputElement {
  const input = document.createElement("input");
  input.className = className;
  input.value = value;
  input.setAttribute("aria-label", label);
  input.disabled = !host;
  return input;
}

/** One row per line: its start time and its words. The duration rides along unseen. */
function show(lines: Line[]): void {
  $("lines").replaceChildren(
    ...lines.map((line) => {
      const row = document.createElement("div");
      row.className = "lyric-row";
      row.dataset.duration = String(line.duration);
      row.append(field("line-start", String(line.start), "Starts at (seconds)"), field("line-text", line.text, "Words"));
      return row;
    }),
  );
}

/** The lines as edited, or what is wrong with them: words trimmed, cleared lines dropped, each time a number >= 0. */
function edited(): Line[] | string {
  const lines: Line[] = [];
  for (const [i, row] of [...$("lines").children].entries()) {
    const text = (row.querySelector<HTMLInputElement>(".line-text")?.value ?? "").trim();
    if (!text) continue;
    const raw = (row.querySelector<HTMLInputElement>(".line-start")?.value ?? "").trim();
    const start = Number(raw);
    if (!raw || !Number.isFinite(start) || start < 0) return `Line ${i + 1} needs a time in seconds, 0 or more.`;
    lines.push({ text, start, duration: Number((row as HTMLElement).dataset.duration) });
  }
  return lines;
}

/** What to say when the server refused to `action` the lines. */
function refusal(action: "save" | "revert", status: number): string {
  if (status === 401) return `Sign in again as a host to ${action}.`;
  if (status === 422) return "The server refused these lines: a line may be at most 300 characters and 60 seconds long.";
  return `Could not ${action} (${status}).`;
}

async function save(): Promise<void> {
  const lines = edited();
  if (typeof lines === "string") {
    $("status").textContent = lines;
    return;
  }
  const res = await fetch(linesUrl, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ lines }) });
  if (!res.ok) {
    $("status").textContent = refusal("save", res.status);
    return;
  }
  $("status").textContent = "Saved: the player now shows these lines.";
  $("revert").hidden = false;
}

async function revert(): Promise<void> {
  const res = await fetch(linesUrl, { method: "DELETE" });
  if (!res.ok) {
    $("status").textContent = refusal("revert", res.status);
    return;
  }
  const versions = (await (await fetch(linesUrl)).json()) as Versions;
  show(versions.original);
  $("revert").hidden = true;
  $("status").textContent = "Back to the song's own lyrics.";
}

/** The link to the song's UltraStar zip: a host's, like every change to the song. */
function offerExport(id: string): void {
  const link = $<HTMLAnchorElement>("export");
  link.href = `/api/v1/songs/${encodeURIComponent(id)}/ultrastar`;
  link.hidden = !host;
}

async function init(): Promise<void> {
  if (!songId) {
    $<HTMLButtonElement>("save").disabled = true;
    $("status").textContent = "Open this page from a song (lyrics.html?id=...).";
    return;
  }
  $<HTMLAnchorElement>("back").href = songPage("player", songId);
  const [song, versions, isAHost] = await Promise.all([
    fetch(`/songs/${encodeURIComponent(songId)}`).then((r) => (r.ok ? (r.json() as Promise<{ title: string; artist?: string | null }>) : null)),
    fetch(linesUrl).then((r) => (r.ok ? (r.json() as Promise<Versions>) : Promise.reject(new Error(`lyrics: ${r.status}`)))),
    isHost(),
  ]);
  host = isAHost;
  if (song) $("title").textContent = song.artist ? `${song.title} - ${song.artist}` : song.title;
  show(versions.edited ?? versions.original);
  $<HTMLButtonElement>("save").disabled = !host;
  $("revert").hidden = !host || versions.edited === null;
  offerExport(songId);
  $("status").textContent = host
    ? `${$("lines").children.length} lines. Change a line's words or time, then save.`
    : "Only a host can change the lyrics: sign in as a host on the Account page.";
}

$("save").onclick = save;
$("revert").onclick = revert;
init().catch((err: unknown) => ($("status").textContent = `Could not load the lyrics: ${describeError(err)}`));

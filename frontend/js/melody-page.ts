// The "Check the notes" page: the melody notes over the vocal track's own pitch, with editing and saving.
import { byId as $ } from "./dom.js";
import { HOST_SESSION_REFUSED, hideKeyForHost, KEY_STORE, keyHeader } from "./host-key.js";
import { analysePitch, createEditor, suspectNotes, type Editor, type PitchPoint } from "./melody-edit.js";
import { songPage } from "./library.js";
import { pitchName } from "./roll.js";
import type { Note } from "./types.js";
const params = new URLSearchParams(location.search);
const songId = params.get("id");
/** What the server keeps of a song's melody: the extracted notes and the saved corrections (or null). */
interface Versions {
  original: Note[];
  edited: Note[] | null;
  version: string; // which corrections these are: sent back as If-Match, so a stale page cannot save over newer ones
}

interface SongInfo {
  title: string;
  artist?: string | null;
  vocal_audio_url?: string | null;
}

const SPAN = 12; // seconds shown at once

const canvas = $<HTMLCanvasElement>("roll");
const context2d = canvas.getContext("2d");
if (!context2d) throw new Error("This browser cannot draw the notes (no 2D canvas).");
const ctx: CanvasRenderingContext2D = context2d;
let editor: Editor | null = null;
/** The editor, once the song has loaded (the handlers only run after that). */
const current = (): Editor => {
  if (!editor) throw new Error("The notes have not loaded yet");
  return editor;
};
let curve: PitchPoint[] = [];
let suspects: number[] = [];
let view = 0; // left edge, seconds
let range = { lo: 48, hi: 72 };
let songLength = 0;
let edited = false; // the server already has corrections
let version: string | undefined; // which corrections the page has, as the server named them
/** What a save or revert from a page opened before someone else's save is told (the server answers 412). */
const STALE = "someone else saved this song's notes after you opened this page. Reload to see their changes.";

function size(): void {
  const dpr = window.devicePixelRatio || 1;
  canvas.width = canvas.clientWidth * dpr;
  canvas.height = canvas.clientHeight * dpr;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
}

const geometry = () => {
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  const rowH = height / (range.hi - range.lo + 1);
  return {
    width,
    height,
    rowH,
    x: (t: number) => ((t - view) / SPAN) * width,
    y: (midi: number) => height - (midi - range.lo + 1) * rowH,
    time: (x: number) => view + (x / width) * SPAN,
    midi: (y: number) => range.lo - 1 + (height - y) / rowH + 0.5,
  };
};

const fold = (midi: number, target: number): number => target + (midi - target) - 12 * Math.round((midi - target) / 12);

function draw(): void {
  const g = geometry();
  ctx.fillStyle = "#111827";
  ctx.fillRect(0, 0, g.width, g.height);
  ctx.font = "10px sans-serif";
  for (let p = range.lo; p <= range.hi; p++) {
    if (p % 12) continue;
    ctx.fillStyle = "#1f2937";
    ctx.fillRect(0, g.y(p), g.width, g.rowH);
    ctx.fillStyle = "#6b7280";
    ctx.fillText(pitchName(p), 4, g.y(p) + g.rowH - 2);
  }
  const notes = current().notes();
  const selected = current().selected();
  notes.forEach((n, i) => {
    if (n.start + n.duration < view || n.start > view + SPAN) return;
    const x = g.x(n.start);
    const w = Math.max(2, (n.duration / SPAN) * g.width);
    ctx.fillStyle = i === selected ? "#f472b6" : "#818cf8";
    ctx.fillRect(x, g.y(n.pitch), w, Math.max(2, g.rowH - 1));
    if (suspects.includes(i)) {
      ctx.strokeStyle = "#f59e0b";
      ctx.lineWidth = 2;
      ctx.strokeRect(x - 1, g.y(n.pitch) - 1, w + 2, Math.max(2, g.rowH - 1) + 2);
    }
  });
  // the vocal's pitch, folded next to the note it falls in (octave slips are not mistakes)
  ctx.fillStyle = "#7dd3fc";
  for (const p of curve) {
    if (p.midi === null || p.t < view || p.t > view + SPAN) continue;
    const note = notes.find((n) => p.t >= n.start && p.t <= n.start + n.duration);
    const midi = note ? fold(p.midi, note.pitch) : p.midi;
    ctx.fillRect(g.x(p.t) - 1, g.y(midi) + g.rowH / 2 - 1, 2, 2);
  }
  const vocal = $<HTMLMediaElement>("vocal");
  const playing = !vocal.paused;
  if (playing) {
    ctx.fillStyle = "#fbbf24";
    ctx.fillRect(g.x(vocal.currentTime) - 1, 0, 2, g.height);
  }
  $("where").textContent = `${view.toFixed(1)}-${(view + SPAN).toFixed(1)} s of ${songLength.toFixed(0)} s`;
  refreshButtons();
}

function refreshButtons(): void {
  const has = editor && current().selected() >= 0;
  for (const id of ["listen", "down", "up", "delete"]) $<HTMLButtonElement>(id).disabled = !has;
  $<HTMLButtonElement>("undo").disabled = !editor || current().changes() === 0;
  $<HTMLButtonElement>("save").disabled = !editor || !current().edited();
  $<HTMLButtonElement>("next-suspect").disabled = !suspects.length;
  $("next-suspect").textContent = suspects.length ? `Next suspect (${suspects.length})` : "No suspects";
}

function scrollTo(t: number): void {
  view = Math.max(0, Math.min(Math.max(0, songLength - SPAN), t));
  $<HTMLInputElement>("position").value = String(view);
  draw();
}

function recheck(): void {
  suspects = suspectNotes(current().notes(), curve);
  draw();
}

function act(fn: () => void): void {
  fn();
  recheck();
}

function listen(): void {
  const n = current().notes()[current().selected()];
  if (!n) return;
  const vocal = $<HTMLMediaElement>("vocal");
  vocal.currentTime = Math.max(0, n.start - 0.5);
  void vocal.play();
  const stopAt = n.start + n.duration + 0.5;
  const tick = () => {
    draw();
    if (vocal.currentTime >= stopAt) vocal.pause();
    if (!vocal.paused) requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}

async function analyse(url: string): Promise<PitchPoint[]> {
  $("status").textContent = "Listening to the vocal track…";
  const data = await (await fetch(url)).arrayBuffer();
  const context = new AudioContext();
  const audio = await context.decodeAudioData(data);
  void context.close();
  const mono = new Float32Array(audio.length);
  for (let c = 0; c < audio.numberOfChannels; c++) {
    const channel = audio.getChannelData(c);
    for (let i = 0; i < mono.length; i++) mono[i] = (mono[i] ?? 0) + (channel[i] ?? 0) / audio.numberOfChannels;
  }
  // a chunk at a time, so the page stays responsive
  const chunk = audio.sampleRate * 10;
  const out: PitchPoint[] = [];
  for (let start = 0; start < mono.length; start += chunk) {
    const part = analysePitch(mono.subarray(start, Math.min(mono.length, start + chunk + 2048)), audio.sampleRate);
    for (const p of part) if (p.t * audio.sampleRate < chunk || start + chunk >= mono.length) out.push({ t: p.t + start / audio.sampleRate, midi: p.midi });
    $("status").textContent = `Listening to the vocal track… ${Math.min(100, Math.round(((start + chunk) / mono.length) * 100))}%`;
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
  return out;
}

/** A signed-in host saves and reverts on their session: no key to type. */
let host = false;

/** The headers a save or revert sends: the key (if any) and the version the page has, so a stale page is refused. */
const changeHeaders = (key: string): Record<string, string> => ({ ...keyHeader(key), ...(version ? { "If-Match": version } : {}) });

async function save(): Promise<void> {
  const key = $<HTMLInputElement>("api-key").value.trim();
  if (!key && !host) {
    $("status").textContent = "Enter the game's API key to save.";
    return;
  }
  if (key) sessionStorage.setItem(KEY_STORE, key);
  const res = await fetch(`/api/v1/songs/${encodeURIComponent(songId ?? "")}/melody`, {
    method: "PUT",
    headers: { "Content-Type": "application/json", ...changeHeaders(key) },
    body: JSON.stringify({ notes: current().notes() }),
  });
  if (!res.ok) {
    if (res.status === 412) $("status").textContent = `Not saved: ${STALE}`;
    else $("status").textContent = res.status === 401 ? (key ? "That API key was not accepted." : HOST_SESSION_REFUSED) : `Could not save (${res.status}).`;
    return;
  }
  version = ((await res.json()) as { version?: string }).version;
  edited = true;
  editor = createEditor(current().notes()); // saved: this is the new starting point
  $("revert").hidden = false;
  $("status").textContent = "Saved: the player now scores against these notes.";
  recheck();
}

async function revert(): Promise<void> {
  const key = $<HTMLInputElement>("api-key").value.trim();
  const res = await fetch(`/api/v1/songs/${encodeURIComponent(songId ?? "")}/melody`, { method: "DELETE", headers: changeHeaders(key) });
  if (res.status === 412) {
    $("status").textContent = `Not reverted: ${STALE}`;
    return;
  }
  if (!res.ok) {
    $("status").textContent = res.status === 401 ? (host && !key ? HOST_SESSION_REFUSED : "Enter the game's API key to revert.") : `Could not revert (${res.status}).`;
    return;
  }
  const versions = (await (await fetch(`/api/v1/songs/${encodeURIComponent(songId ?? "")}/melody`)).json()) as Versions;
  editor = createEditor(versions.original);
  version = versions.version;
  edited = false;
  $("revert").hidden = true;
  $("status").textContent = "Back to the notes as they were extracted.";
  recheck();
}

async function init(): Promise<void> {
  if (!songId) {
    $("status").textContent = "Open this page from a song (melody.html?id=...).";
    return;
  }
  $<HTMLAnchorElement>("back").href = songPage("player", songId);
  $<HTMLAnchorElement>("compare").href = songPage("lab", songId);
  $<HTMLInputElement>("api-key").value = sessionStorage.getItem(KEY_STORE) ?? "";
  const [song, versions] = await Promise.all([
    fetch(`/songs/${encodeURIComponent(songId)}`).then((r) => (r.ok ? (r.json() as Promise<SongInfo>) : Promise.reject(new Error(`song: ${r.status}`)))),
    fetch(`/api/v1/songs/${encodeURIComponent(songId)}/melody`).then((r) => (r.ok ? (r.json() as Promise<Versions>) : Promise.reject(new Error(`notes: ${r.status}`)))),
  ]);
  $("title").textContent = song.artist ? `${song.title} - ${song.artist}` : song.title;
  edited = versions.edited !== null;
  version = versions.version;
  $("revert").hidden = !edited;
  editor = createEditor(versions.edited ?? versions.original);
  const all = current().notes();
  const pitches = all.map((n) => n.pitch).sort((a, b) => a - b);
  range = { lo: (pitches[0] ?? 48) - 3, hi: (pitches.at(-1) ?? 72) + 3 };
  songLength = Math.max(0, ...all.map((n) => n.start + n.duration));
  $<HTMLInputElement>("position").max = String(Math.max(0, songLength - SPAN));
  size();
  draw();
  if (song.vocal_audio_url) {
    $<HTMLMediaElement>("vocal").src = song.vocal_audio_url;
    curve = await analyse(song.vocal_audio_url);
    recheck();
    $("status").textContent = `${suspects.length} of ${all.length} notes look doubtful. Click one to check it.`;
  } else {
    $("status").textContent = "This song has no separate vocal track, so there is nothing to check the notes against.";
  }
}

canvas.addEventListener("click", (event) => {
  const g = geometry();
  const rect = canvas.getBoundingClientRect();
  current().select(current().noteAt(g.time(event.clientX - rect.left), g.midi(event.clientY - rect.top)));
  canvas.focus();
  draw();
});
canvas.addEventListener("keydown", (event) => {
  if (!editor) return;
  const big = event.shiftKey ? 12 : 1;
  if (event.key === "ArrowUp") act(() => current().move(big));
  else if (event.key === "ArrowDown") act(() => current().move(-big));
  else if (event.key === "Delete" || event.key === "Backspace") act(() => current().remove());
  else if (event.key === "z" && (event.ctrlKey || event.metaKey)) act(() => current().undo());
  else if (event.key === " ") listen();
  else return;
  event.preventDefault();
});
const position = $<HTMLInputElement>("position");
position.oninput = () => scrollTo(Number(position.value));
$("up").onclick = () => act(() => current().move(1));
$("down").onclick = () => act(() => current().move(-1));
$("delete").onclick = () => act(() => current().remove());
$("undo").onclick = () => act(() => current().undo());
$("listen").onclick = listen;
$("save").onclick = save;
$("revert").onclick = revert;
$("next-suspect").onclick = () => {
  const after = suspects.find((i) => i > current().selected()) ?? suspects[0];
  if (after === undefined) return;
  current().select(after);
  scrollTo((current().notes()[after]?.start ?? 0) - SPAN / 3);
};
window.addEventListener("resize", () => { size(); draw(); });
void hideKeyForHost($("api-key")).then((yes) => (host = yes));
init().catch((err: unknown) => ($("status").textContent = `Could not load the song: ${err instanceof Error ? err.message : String(err)}`));

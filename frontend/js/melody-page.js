// The "Check the notes" page: the melody notes over the vocal track's own pitch, with editing and saving.
import { analysePitch, createEditor, suspectNotes } from "./melody-edit.js";
import { pitchName } from "./roll.js";

const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);
const songId = params.get("id");
const SPAN = 12; // seconds shown at once
const KEY_STORE = "apiKey";

const canvas = $("roll");
const ctx = canvas.getContext("2d");
let editor = null;
let curve = [];
let suspects = [];
let view = 0; // left edge, seconds
let range = { lo: 48, hi: 72 };
let songLength = 0;
let edited = false; // the server already has corrections

function size() {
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
    x: (t) => ((t - view) / SPAN) * width,
    y: (midi) => height - (midi - range.lo + 1) * rowH,
    time: (x) => view + (x / width) * SPAN,
    midi: (y) => range.lo - 1 + (height - y) / rowH + 0.5,
  };
};

const fold = (midi, target) => target + (midi - target) - 12 * Math.round((midi - target) / 12);

function draw() {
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
  const notes = editor.notes();
  const selected = editor.selected();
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
  const playing = !$("vocal").paused;
  if (playing) {
    ctx.fillStyle = "#fbbf24";
    ctx.fillRect(g.x($("vocal").currentTime) - 1, 0, 2, g.height);
  }
  $("where").textContent = `${view.toFixed(1)}-${(view + SPAN).toFixed(1)} s of ${songLength.toFixed(0)} s`;
  refreshButtons();
}

function refreshButtons() {
  const has = editor && editor.selected() >= 0;
  for (const id of ["listen", "down", "up", "delete"]) $(id).disabled = !has;
  $("undo").disabled = !editor || editor.changes() === 0;
  $("save").disabled = !editor || !editor.edited();
  $("next-suspect").disabled = !suspects.length;
  $("next-suspect").textContent = suspects.length ? `Next suspect (${suspects.length})` : "No suspects";
}

function scrollTo(t) {
  view = Math.max(0, Math.min(Math.max(0, songLength - SPAN), t));
  $("position").value = String(view);
  draw();
}

function recheck() {
  suspects = suspectNotes(editor.notes(), curve);
  draw();
}

function act(fn) {
  fn();
  recheck();
}

function listen() {
  const n = editor.notes()[editor.selected()];
  if (!n) return;
  const vocal = $("vocal");
  vocal.currentTime = Math.max(0, n.start - 0.5);
  vocal.play();
  const stopAt = n.start + n.duration + 0.5;
  const tick = () => {
    draw();
    if (vocal.currentTime >= stopAt) vocal.pause();
    if (!vocal.paused) requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}

async function analyse(url) {
  $("status").textContent = "Listening to the vocal track…";
  const data = await (await fetch(url)).arrayBuffer();
  const context = new AudioContext();
  const audio = await context.decodeAudioData(data);
  context.close();
  const mono = new Float32Array(audio.length);
  for (let c = 0; c < audio.numberOfChannels; c++) {
    const channel = audio.getChannelData(c);
    for (let i = 0; i < mono.length; i++) mono[i] += channel[i] / audio.numberOfChannels;
  }
  // a chunk at a time, so the page stays responsive
  const chunk = audio.sampleRate * 10;
  const out = [];
  for (let start = 0; start < mono.length; start += chunk) {
    const part = analysePitch(mono.subarray(start, Math.min(mono.length, start + chunk + 2048)), audio.sampleRate);
    for (const p of part) if (p.t * audio.sampleRate < chunk || start + chunk >= mono.length) out.push({ t: p.t + start / audio.sampleRate, midi: p.midi });
    $("status").textContent = `Listening to the vocal track… ${Math.min(100, Math.round(((start + chunk) / mono.length) * 100))}%`;
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
  return out;
}

async function save() {
  const key = $("api-key").value.trim();
  if (!key) {
    $("status").textContent = "Enter the game's API key to save.";
    return;
  }
  sessionStorage.setItem(KEY_STORE, key);
  const res = await fetch(`/api/v1/songs/${encodeURIComponent(songId)}/melody`, {
    method: "PUT",
    headers: { "Content-Type": "application/json", "X-API-Key": key },
    body: JSON.stringify({ notes: editor.notes() }),
  });
  if (!res.ok) {
    $("status").textContent = res.status === 401 ? "That API key was not accepted." : `Could not save (${res.status}).`;
    return;
  }
  edited = true;
  editor = createEditor(editor.notes()); // saved: this is the new starting point
  $("revert").hidden = false;
  $("status").textContent = "Saved: the player now scores against these notes.";
  recheck();
}

async function revert() {
  const key = $("api-key").value.trim();
  const res = await fetch(`/api/v1/songs/${encodeURIComponent(songId)}/melody`, { method: "DELETE", headers: { "X-API-Key": key } });
  if (!res.ok) {
    $("status").textContent = res.status === 401 ? "Enter the game's API key to revert." : `Could not revert (${res.status}).`;
    return;
  }
  const versions = await (await fetch(`/api/v1/songs/${encodeURIComponent(songId)}/melody`)).json();
  editor = createEditor(versions.original);
  edited = false;
  $("revert").hidden = true;
  $("status").textContent = "Back to the notes as they were extracted.";
  recheck();
}

async function init() {
  if (!songId) {
    $("status").textContent = "Open this page from a song (melody.html?id=...).";
    return;
  }
  $("back").href = `player.html?id=${encodeURIComponent(songId)}`;
  $("api-key").value = sessionStorage.getItem(KEY_STORE) ?? "";
  const [song, versions] = await Promise.all([
    fetch(`/songs/${encodeURIComponent(songId)}`).then((r) => (r.ok ? r.json() : Promise.reject(new Error(`song: ${r.status}`)))),
    fetch(`/api/v1/songs/${encodeURIComponent(songId)}/melody`).then((r) => (r.ok ? r.json() : Promise.reject(new Error(`notes: ${r.status}`)))),
  ]);
  $("title").textContent = song.artist ? `${song.title} - ${song.artist}` : song.title;
  edited = versions.edited !== null;
  $("revert").hidden = !edited;
  editor = createEditor(versions.edited ?? versions.original);
  const all = editor.notes();
  const pitches = all.map((n) => n.pitch).sort((a, b) => a - b);
  range = { lo: (pitches[0] ?? 48) - 3, hi: (pitches.at(-1) ?? 72) + 3 };
  songLength = Math.max(0, ...all.map((n) => n.start + n.duration));
  $("position").max = String(Math.max(0, songLength - SPAN));
  size();
  draw();
  if (song.vocal_audio_url) {
    $("vocal").src = song.vocal_audio_url;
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
  editor.select(editor.noteAt(g.time(event.clientX - rect.left), g.midi(event.clientY - rect.top)));
  canvas.focus();
  draw();
});
canvas.addEventListener("keydown", (event) => {
  if (!editor) return;
  const big = event.shiftKey ? 12 : 1;
  if (event.key === "ArrowUp") act(() => editor.move(big));
  else if (event.key === "ArrowDown") act(() => editor.move(-big));
  else if (event.key === "Delete" || event.key === "Backspace") act(() => editor.remove());
  else if (event.key === "z" && (event.ctrlKey || event.metaKey)) act(() => editor.undo());
  else if (event.key === " ") listen();
  else return;
  event.preventDefault();
});
$("position").oninput = () => scrollTo(Number($("position").value));
$("up").onclick = () => act(() => editor.move(1));
$("down").onclick = () => act(() => editor.move(-1));
$("delete").onclick = () => act(() => editor.remove());
$("undo").onclick = () => act(() => editor.undo());
$("listen").onclick = listen;
$("save").onclick = save;
$("revert").onclick = revert;
$("next-suspect").onclick = () => {
  const after = suspects.find((i) => i > editor.selected()) ?? suspects[0];
  if (after === undefined) return;
  editor.select(after);
  scrollTo(editor.notes()[after].start - SPAN / 3);
};
window.addEventListener("resize", () => { size(); draw(); });
init().catch((err) => ($("status").textContent = `Could not load the song: ${err.message}`));

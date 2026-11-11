import { fetchSong, normalizeSong } from "./api.js";
import { mockRaw, synthWavBlobUrl } from "./mock.js";
import { drawRoll, pitchRange } from "./roll.js";
import { createLyricsView } from "./lyrics-view.js";
import { createTransport } from "./transport.js";

const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);
const useMock = params.has("mock");

async function load() {
  if (useMock) {
    const raw = mockRaw();
    raw.audioBlobUrl = synthWavBlobUrl(raw.melody_notes);
    return normalizeSong(raw);
  }
  const id = params.get("id") ?? $("song-id").value.trim();
  if (!id) throw new Error("Choose a song below, or open with ?mock=1.");
  return fetchSong(id);
}

function setup(song) {
  const audio = $("audio");
  const canvas = $("roll");
  const ctx = canvas.getContext("2d");
  const range = pitchRange(song.notes);
  const view = createLyricsView($("lyrics"), song.lines, { timed: song.lyricsTimed });
  $("lyrics-note").hidden = song.lyricsTimed;
  $("title").textContent = song.artist ? `${song.title} - ${song.artist}` : song.title;
  audio.src = song.audioUrl;

  const size = () => {
    const dpr = window.devicePixelRatio || 1;
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { width: w, height: h };
  };
  let dims = size();
  const render = (t) => {
    drawRoll(ctx, song.notes, t, { ...dims, range });
    view.update(t);
    $("time").textContent = `${t.toFixed(1)}s`;
    canvas.dataset.time = t.toFixed(2);
  };
  window.addEventListener("resize", () => { dims = size(); render(audio.currentTime); });
  const transport = createTransport(audio, render);

  $("play").onclick = () => (audio.paused ? audio.play() : audio.pause());
  audio.addEventListener("play", () => ($("play").textContent = "Pause"));
  audio.addEventListener("pause", () => ($("play").textContent = "Play"));
  $("restart").onclick = () => transport.seek(0);
  render(0);
}

async function init() {
  $("status").textContent = useMock ? "Mock data mode (no backend)" : "";
  $("song-form").hidden = useMock;
  const go = async () => {
    try {
      $("status").textContent = "Loading...";
      const song = await load();
      $("player").hidden = false; // must be visible before the canvas is sized
      setup(song);
      $("status").textContent = useMock ? "Mock data mode (no backend)" : "";
    } catch (e) {
      $("status").textContent = e.message;
    }
  };
  $("song-form").onsubmit = (e) => { e.preventDefault(); go(); };
  if (useMock || params.get("id")) go();
}
init();

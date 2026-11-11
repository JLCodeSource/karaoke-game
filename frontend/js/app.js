import { fetchSong, normalizeSong } from "./api.js";
import { mockRaw, synthWavBlobUrl, createFakeSinger } from "./mock.js";
import { drawRoll, pitchRange } from "./roll.js";
import { createLyricsView } from "./lyrics-view.js";
import { createTransport } from "./transport.js";
import { createScorer, midiName } from "./score.js";
import { startMic } from "./mic.js";

const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);
const useMock = params.has("mock");
const fakeMic = params.has("fakemic");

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
  const scorer = createScorer(song.notes);
  let micLatency = 0; // the capture window's own delay, known once the microphone is open
  let mic = null;
  let singerMidi = null;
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
    drawRoll(ctx, song.notes, t, { ...dims, range, grades: mic ? scorer.grades(t) : undefined, singer: mic ? { midi: singerMidi } : undefined });
    view.update(t);
    $("time").textContent = `${t.toFixed(1)}s`;
    canvas.dataset.time = t.toFixed(2);
    if (mic) {
      $("score").textContent = String(scorer.summary(t).score);
      $("score").dataset.value = $("score").textContent;
    }
  };
  window.addEventListener("resize", () => { dims = size(); render(audio.currentTime); });
  const transport = createTransport(audio, render);

  const onFrame = (frame) => {
    const { midi } = frame;
    singerMidi = midi;
    $("pitch").textContent = midi === null ? "-" : midiName(midi);
    if (!audio.paused) scorer.addSample(audio.currentTime - micLatency, midi);
  };

  async function enableMic() {
    $("mic").disabled = true;
    try {
      if (fakeMic) {
        mic = createFakeSinger(song.notes, () => audio.currentTime, onFrame);
      } else {
        mic = await startMic(onFrame);
        micLatency = mic.windowDelay;
      }
      $("mic").textContent = "Microphone on";
      $("score-box").hidden = false;
      render(audio.currentTime);
    } catch (e) {
      $("status").textContent = `Microphone unavailable: ${e.message}`;
      $("mic").disabled = false;
    }
  }
  $("mic").onclick = enableMic;

  const showResults = () => {
    if (!mic) return;
    const r = scorer.summary();
    $("final-score").textContent = String(r.score);
    $("result-detail").textContent = `${r.counts.perfect} perfect, ${r.counts.good} good, ${r.counts.ok} ok, ${r.counts.miss} missed - longest streak ${r.bestStreak}`;
    $("results").hidden = false;
  };
  const restart = () => { scorer.reset(); $("results").hidden = true; transport.seek(0); };

  $("play").onclick = () => (audio.paused ? audio.play() : audio.pause());
  audio.addEventListener("play", () => ($("play").textContent = "Pause"));
  audio.addEventListener("pause", () => ($("play").textContent = "Play"));
  audio.addEventListener("ended", showResults);
  $("restart").onclick = restart;
  $("again").onclick = () => { restart(); audio.play(); };
  render(0);
  if (fakeMic) enableMic();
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

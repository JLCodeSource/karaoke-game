import { fetchSong, normalizeSong } from "./api.js";
import { listSongs } from "./ingest.js";
import { mockRaw, synthWavBlobUrl, createFakeSinger } from "./mock.js";
import { drawRoll, pitchRange } from "./roll.js";
import { createLyricsView } from "./lyrics-view.js";
import { createTransport } from "./transport.js";
import { createScorer, midiName } from "./score.js";
import { startMic, playClicks } from "./mic.js";
import { detectOnsets, estimateLatency, loadLatency, saveLatency } from "./calibration.js";
import { followClock } from "./guide.js";
import { createElementMixer, createMixer, loadLevels, saveLevels } from "./mix.js";
import { applyShift, clampShift, describeShift, loadKey, saveKey } from "./key.js";
import { heldNote, loadRange, saveRange, suggestShift } from "./voice-range.js";
import { STEP, clampOffset, formatOffset, loadNudge, lyricTime, saveNudge } from "./offset.js";

const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);
const useMock = params.has("mock");
const fakeMic = params.has("fakemic");
const debugPitch = params.has("debug"); // ?debug shows the raw pitch readings, for tuning the voicing gate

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
  // Key change: the note targets move at once; the audio goes through a pitch shifter, loaded the first time.
  let shift = loadKey(song.id);
  const originalPitches = applyShift(song.notes, shift); // the pitches as stored, before any shift
  let shiftDelay = 0; // seconds the shifter holds the sound back; the song clock is moved back by as much
  let range = pitchRange(song.notes);
  const view = createLyricsView($("lyrics"), song.lines, { timed: song.lyricsTimed });
  const scorer = createScorer(song.notes, { latency: loadLatency() });
  let nudge = loadNudge(song.id); // this browser's adjustment, on top of the song's own lyric offset
  const showOffset = () => ($("lyrics-offset").textContent = formatOffset(clampOffset(song.lyricOffset + nudge)));
  showOffset();
  let micLatency = 0; // the capture window's own delay, known once the microphone is open
  let mic = null;
  let singerMidi = null;
  $("lyrics-note").hidden = song.lyricsTimed;
  $("title").textContent = song.artist ? `${song.title} - ${song.artist}` : song.title;
  audio.src = song.audioUrl;
  const guideAudio = song.vocalUrl ? $("guide-audio") : null;
  if (guideAudio) guideAudio.src = song.vocalUrl;
  const levels = loadLevels();
  const follower = guideAudio ? followClock(audio, guideAudio, levels.guide > 0) : null;
  // The mixer is made on the first press of Play (browsers only start audio after a click), once per page.
  let mixer = null;
  const getMixer = () => {
    if (mixer) return mixer;
    const elements = { music: audio, guide: guideAudio };
    try {
      mixer = createMixer(new AudioContext({ latencyHint: "interactive" }), elements, levels);
    } catch {
      mixer = createElementMixer(elements, levels);
    }
    return mixer;
  };
  const bindLevel = (id, name, after) => {
    const slider = $(id);
    slider.value = String(levels[name]);
    after?.(levels[name]);
    slider.oninput = () => {
      levels[name] = Number(slider.value);
      mixer?.setLevel(name, levels[name]);
      saveLevels(levels);
      after?.(levels[name]);
    };
  };
  bindLevel("music-level", "music");
  bindLevel("guide", "guide", (v) => follower?.setActive(v > 0));
  bindLevel("monitor-level", "monitor", (v) => ($("headphones").hidden = v === 0 || $("monitor-box").hidden));
  $("guide-box").hidden = !guideAudio;

  let stretchReady = null; // one shifter per page, loaded the first time it is needed
  let keyJob = 0; // only the latest key change may touch the audio: clicks can overtake a slow load
  async function applyKeyAudio() {
    if (!mixer?.canShift) return;
    const job = ++keyJob;
    if (shift === 0) {
      mixer.setShifter(null);
      shiftDelay = 0;
      return;
    }
    stretchReady ??= import("../vendor/signalsmith-stretch/SignalsmithStretch.mjs").then(async ({ default: SignalsmithStretch }) => {
      const node = await SignalsmithStretch(mixer.context);
      node.start();
      return node;
    });
    const stretch = await stretchReady;
    if (job !== keyJob) return;
    stretch.schedule({ semitones: shift });
    mixer.setShifter(stretch);
    const delay = await stretch.latency();
    if (job === keyJob) shiftDelay = delay;
  }
  const setKey = (next) => {
    shift = clampShift(next);
    applyShift(song.notes, shift, originalPitches);
    range = pitchRange(song.notes);
    saveKey(song.id, shift);
    $("key-value").textContent = describeShift(shift);
    if (mixer && !mixer.canShift) $("status").textContent = "This browser cannot change the key of the music (no Web Audio).";
    applyKeyAudio()
      .catch((err) => ($("status").textContent = `Key change unavailable: ${err.message}`))
      .finally(() => render(songTime()));
  };
  const songTime = () => audio.currentTime - shiftDelay;
  $("key-value").textContent = describeShift(shift);
  $("key-down").onclick = () => setKey(shift - 1);
  $("key-up").onclick = () => setKey(shift + 1);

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
    view.update(lyricTime(t, song.lyricOffset + nudge));
    $("time").textContent = `${t.toFixed(1)}s`;
    canvas.dataset.time = t.toFixed(2);
    if (mic) {
      $("score").textContent = String(scorer.summary(t).score);
      $("score").dataset.value = $("score").textContent;
    }
  };
  window.addEventListener("resize", () => { dims = size(); render(songTime()); });
  const transport = createTransport(audio, (t) => render(t - shiftDelay));

  let levelSink = null; // set while calibrating: receives every frame's level
  const onFrame = (frame) => {
    const { midi } = frame;
    levelSink?.(frame);
    singerMidi = midi;
    if (debugPitch) {
      const { hz = null, clarity = 0, rms = 0 } = frame;
      $("pitch-debug").hidden = false;
      $("pitch-debug").textContent = `${hz === null ? "-" : hz.toFixed(1)} Hz  clarity ${clarity.toFixed(2)}  level ${rms.toFixed(3)}`;
    }
    $("pitch").textContent = midi === null ? "-" : midiName(midi);
    if (!audio.paused) scorer.addSample(songTime() - micLatency, midi);
  };
  // Key suggestion: your range (held lowest and highest notes, remembered), then the key that fits it.
  const holdNote = async (prompt) => {
    $("status").textContent = prompt;
    const frames = [];
    levelSink = ({ midi }) => frames.push(midi);
    await new Promise((resolve) => setTimeout(resolve, 3500));
    levelSink = null;
    return heldNote(frames);
  };
  const findRange = async () => {
    if (!mic) {
      $("status").textContent = "Turn the microphone on first, then sing your lowest and highest notes.";
      return null;
    }
    audio.pause();
    const low = await holdNote("Sing your lowest comfortable note and hold it...");
    const high = await holdNote("Now your highest comfortable note, and hold it...");
    if (low === null || high === null || high - low < 5) {
      $("status").textContent = "Could not hear two steady notes - try again, a little louder.";
      return null;
    }
    const range = { low, high };
    saveRange(range);
    $("status").textContent = `Your range: ${midiName(low)} to ${midiName(high)}.`;
    return range;
  };
  const suggestKey = async (range) => {
    if (!range) return;
    const original = song.notes.map((n, i) => ({ ...n, pitch: originalPitches[i] }));
    const found = suggestShift(original, range);
    if (!found) return;
    setKey(found.shift);
    const voice = `${midiName(range.low)}-${midiName(range.high)}`;
    const octave = found.octave < 0 ? ", singing an octave lower" : found.octave > 0 ? ", singing an octave higher" : "";
    $("status").textContent = found.fits
      ? `${describeShift(found.shift)} suits your range (${voice})${octave}.`
      : `Nothing fits all of your range (${voice}); ${describeShift(found.shift)} is the closest${octave}.`;
  };
  $("key-suggest").onclick = async () => suggestKey(loadRange() ?? (await findRange()));
  $("range-again").onclick = async () => suggestKey(await findRange());
  const applyLatency = (seconds) => { scorer.options.latency = seconds; $("latency").textContent = `${Math.round(seconds * 1000)} ms`; };
  applyLatency(scorer.options.latency);

  async function enableMic() {
    $("mic").disabled = true;
    try {
      if (fakeMic) {
        mic = createFakeSinger(song.notes, songTime, onFrame);
      } else {
        mic = await startMic(onFrame);
        micLatency = mic.windowDelay;
        const mix = getMixer();
        if (mix.canMonitor && mic.stream) {
          mix.attachMic(mic.stream);
          $("monitor-box").hidden = false;
          $("headphones").hidden = levels.monitor === 0;
        }
      }
      $("mic").textContent = "Microphone on";
      $("calibrate").disabled = fakeMic;
      $("score-box").hidden = false;
      render(audio.currentTime);
    } catch (e) {
      $("status").textContent = `Microphone unavailable: ${e.message}`;
      $("mic").disabled = false;
    }
  }
  $("mic").onclick = enableMic;

  $("calibrate").onclick = async () => {
    if (!mic || fakeMic) return;
    $("calibrate").disabled = true;
    $("status").textContent = 'Tap, clap or say "ta" on each click...';
    const frames = [];
    levelSink = ({ rms }) => frames.push({ t: performance.now() / 1000, rms });
    const clicks = await playClicks();
    await new Promise((resolve) => setTimeout(resolve, (clicks.at(-1) - performance.now() / 1000 + 1) * 1000));
    levelSink = null;
    const latency = estimateLatency(clicks, detectOnsets(frames));
    if (latency === null) {
      $("status").textContent = "Could not hear enough taps - try again a little louder.";
    } else {
      const seconds = Math.max(0, latency);
      applyLatency(seconds);
      saveLatency(seconds);
      $("status").textContent = `Latency set to ${Math.round(seconds * 1000)} ms.`;
    }
    $("calibrate").disabled = false;
  };

  const showResults = () => {
    if (!mic) return;
    const r = scorer.summary();
    $("final-score").textContent = String(r.score);
    $("result-detail").textContent = `${r.counts.perfect} perfect, ${r.counts.good} good, ${r.counts.ok} ok, ${r.counts.miss} missed - longest streak ${r.bestStreak}`;
    $("results").hidden = false;
  };
  const restart = () => { scorer.reset(); $("results").hidden = true; transport.seek(0); };

  $("play").onclick = async () => {
    if (!audio.paused) return audio.pause();
    await getMixer().resume();
    await applyKeyAudio().catch((err) => ($("status").textContent = `Key change unavailable: ${err.message}`));
    return audio.play();
  };
  audio.addEventListener("play", () => ($("play").textContent = "Pause"));
  audio.addEventListener("pause", () => ($("play").textContent = "Play"));
  audio.addEventListener("ended", showResults);
  $("restart").onclick = restart;
  const shiftLyrics = (delta) => {
    nudge = clampOffset(nudge + delta);
    saveNudge(song.id, nudge);
    showOffset();
    render(audio.currentTime);
  };
  $("lyrics-earlier").onclick = () => shiftLyrics(-STEP);
  $("lyrics-later").onclick = () => shiftLyrics(STEP);
  $("again").onclick = () => { restart(); audio.play(); };
  render(0);
  if (fakeMic) enableMic();
}

async function showSongList() {
  try {
    const songs = (await listSongs()).filter((s) => s.status === "completed");
    const ul = $("song-list");
    ul.textContent = "";
    for (const s of songs) {
      const li = document.createElement("li");
      const a = document.createElement("a");
      a.href = `?id=${encodeURIComponent(s.song_id)}`;
      a.textContent = s.artist ? `${s.title} - ${s.artist}` : s.title;
      li.append(a);
      ul.append(li);
    }
    $("song-list-box").hidden = songs.length === 0;
  } catch {
    /* no backend or no songs yet: the id box still works */
  }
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
  else showSongList();
}
init();

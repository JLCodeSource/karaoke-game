import { createSecondSinger, type SingerFeed } from "./second-singer.js";
import { resultOf, voicedAny, type SingerResult } from "./singer-track.js";
import { partyUrl, playMode } from "./play-mode.js";
import { fetchSong, normalizeSong } from "./api.js";
import { needHost, showNeedHost } from "./host-key.js";
import { describeSaved, saveGuestResult, saveResult, songBoard } from "./performances.js";
import { whoAmI, type Player } from "./account.js";
import { describeDifficulty, stars } from "./difficulty.js";
import { changeSong, explainStatus, fetchStatus, listSongs } from "./ingest.js";
import { wordTimingOutcome } from "./word-timing.js";
import { SORTS, applyLibrary, coverUrl, debounce, describeSong, libraryParams, songPage, type SongSummary } from "./library.js";
import { createReporter, installBackingHook, installControlHook, installSecondSingerHook } from "./tv-bridge.js";
import { applyControl, type PlayingPage } from "./play-controls.js";
import { loadVoiceLevel, saveVoiceLevel } from "./voice-stage.js";
import { createQueueClient, describeQueueError, inOrder, describeTurn, mayChange, nextWaiting, parseSingers, turnUrl } from "./queue.js";

const queue = createQueueClient();

import { mockRaw, synthWavBlobUrl, createFakeSinger } from "./mock.js";
import { DEFAULTS as ROLL, drawRoll, pitchRange } from "./roll.js";
import { createTrail, trailPath } from "./trail.js";
import { createTraceSession, toTraceFrame, traceDownload, traceRequested, type TraceOutcome, type TraceSource } from "./pitch-trace.js";
import { JUMP_SECONDS, jumpTarget, notesAfter } from "./jump.js";
import { sungNotes } from "./sung-notes.js";
import { createRecorder, ghostRuns, loadGhost, saveIfBest } from "./ghost.js";
import { COMBO_SHOW_AT, comboOf, formatCombo, formatComboResult, type ComboResult } from "./combo.js";
import { SCENES, loadScene, saveScene, sceneColors, sceneMaker, type SceneId } from "./backdrop.js";
import { createEffects, loadEffects, loadEffectsSound, saveEffects, saveEffectsSound } from "./effects.js";
import { LOW_MOTION_FRAME_MS, loadLowMotion, prefersReducedMotion, saveLowMotion } from "./motion.js";
import { JUDGEMENT_LABELS, createJudgementTracker, formatTally, judgementsUpTo, type Judgement, type Tally } from "./judgement.js";
import { breakdown, createLineJudge, type LineRow } from "./line-score.js";
import { SPEEDS, createPractice, describeLoop, loopFor, playFrom, type PassResult } from "./practice.js";
import { createLyricsView } from "./lyrics-view.js";
import { cueAt, type Cue as CountdownCue } from "./countdown.js";
import { createTransport, heardDelay } from "./transport.js";
import { formatAudioDelay, loadAudioDelay, saveAudioDelay, stepAudioDelay } from "./audio-delay.js";
import { createScorer, formatCounts, midiName, type Summary } from "./score.js";
import { MicUnsupportedError, startMic, playClicks, type MicHandle } from "./mic.js";
import { setupPhoneBox } from "./phone-box.js";
import { createTakeKeeper } from "./recordings.js";
import { detectOnsets, estimateLatency, loadLatency, saveLatency } from "./calibration.js";
import { followClock } from "./guide.js";
import { describeOption, fetchStemOptions, keptStemsOf, stemUrls, switchStems } from "./stem-options.js";
import { createStemRig, type StemRig } from "./stem-rig.js";
import { createElementMixer, createMixer, loadLevels, mixModeOf, saveLevels, withMixMode, type Channel, type Mixer } from "./mix.js";
import { applyShift, clampShift, describeShift, loadKey, saveKey } from "./key.js";
import { heldNote, loadRange, saveRange, suggestShift, type VoiceRange } from "./voice-range.js";
import { SHOW, loadSingerName, loadBoard, recordScore, saveSingerName, type BoardEntry } from "./scores.js";
import { readText, writeText } from "./number-storage.js";
import { STEP, clampOffset, formatOffset, loadNudge, lyricTime, saveNudge } from "./offset.js";

import { byId as $, makeBadge, makeButton, setText, keyIsTaken } from "./dom.js";
import { describeError } from "./errors.js";
import { insecureNotice, showSecureNotice } from "./secure-context.js";
import { remoteLink } from "./tv.js";
import type { StretchNode } from "../vendor/signalsmith-stretch/SignalsmithStretch.mjs";
import type { Song } from "./types.js";
const params = new URLSearchParams(location.search);
const useMock = params.has("mock");
const fakeMic = params.has("fakemic");
/** How much bigger the hit effects are on the TV, seen from across a room. */
const TV_EFFECTS_SCALE = 2;
/** The jump each arrow key makes. */
const JUMP_KEYS: Readonly<Record<string, number>> = { ArrowLeft: -JUMP_SECONDS, ArrowRight: JUMP_SECONDS };
/** The level the Vocals toggle brings the original singer in at, before the singer has chosen one. */
const VOCALS_ON = 0.5;
const tvMode = params.has("tv"); // inside the TV page's frame (tv.html): starts by itself and reports to that page
const report = createReporter(tvMode && window.parent !== window ? window.parent : null, location.origin);
/** One report of what the singer is doing: the microphone's, or the pretend singer's (which has no pitch details). */
interface Frame {
  midi: number | null;
  hz?: number | null;
  clarity?: number;
  rms?: number;
}

const debugParam = params.get("debug"); // carried through song choices so the flag survives the page change
const debugSuffix = debugParam === null ? "" : `&debug=${encodeURIComponent(debugParam)}`;
const debugging = debugParam !== null; // ?debug: the raw pitch readings, the song id box, the host tools
// ?debug=pitch also keeps every pitch frame of a run and uploads it when the run stops (docs/testing.md); the detector
// runs here on the player whichever microphone the sound came from, so this is the one place that traces.
const trace = createTraceSession({ enabled: traceRequested(location.search) });
let traceSource: TraceSource = fakeMic ? "fake" : "laptop";

async function load(): Promise<Song> {
  if (useMock) {
    const raw = mockRaw();
    raw.audioBlobUrl = synthWavBlobUrl(normalizeSong(raw).notes);
    return normalizeSong(raw);
  }
  const id = params.get("id") ?? $<HTMLInputElement>("song-id").value.trim();
  if (!id) throw new Error("Choose a song below, or open with ?mock=1.");
  return fetchSong(id);
}

/**
 * The separation selector: shown when the song has several options; choosing one plays its stems from the same moment.
 * The stem mixer follows the option: its kept stems (drums, bass, ...) can be muted or soloed.
 */
async function setupStems(songId: string, music: HTMLAudioElement, guide: HTMLAudioElement | null, rig: StemRig): Promise<void> {
  const found = await fetchStemOptions(songId);
  const active = found?.active ?? found?.options[0];
  if (found && active) rig.setStems(songId, active, keptStemsOf(found, active));
  if (!found || found.options.length < 2) return;
  const select = $<HTMLSelectElement>("stems");
  for (const name of found.options) select.append(new Option(describeOption(name), name));
  select.value = active ?? "";
  select.onchange = () => {
    switchStems({ music, guide }, stemUrls(songId, select.value));
    rig.setStems(songId, select.value, keptStemsOf(found, select.value));
  };
  $("stems-box").hidden = false;
}

function setup(loaded: Song): void {
  const audio = $<HTMLAudioElement>("audio");
  const canvas = $<HTMLCanvasElement>("roll");
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("This browser cannot draw the roll (no 2D canvas).");
  // Key change: the note targets move at once; the audio goes through a pitch shifter, loaded the first time.
  let nudge = loadNudge(loaded.id); // this browser's adjustment, on top of the song's own lyric offset
  // only what is sung in a line is drawn and scored, by the offset as it was when the song opened
  const heardOffset = loaded.lyricOffset + nudge;
  const song: Song = { ...loaded, notes: sungNotes(loaded.notes, loaded.lines, { timed: loaded.lyricsTimed, offset: heardOffset }) };
  let shift = loadKey(song.id);
  const originalPitches = applyShift(song.notes, shift); // the pitches as stored, before any shift
  let shiftDelay = 0; // seconds the shifter holds the sound back; the song clock is moved back by as much
  let range = pitchRange(song.notes);
  const view = createLyricsView($("lyrics"), song.lines, { timed: song.lyricsTimed });
  const scorer = createScorer(song.notes, { latency: loadLatency() });
  const recorder = createRecorder(); // this attempt's whole line, kept if it beats your best
  let ghost = loadGhost(song.id);
  const showGhostToggle = () => {
    $("ghost-box").hidden = !ghost;
    if (ghost) $("ghost-best").textContent = String(ghost.score);
  };
  showGhostToggle();
  $<HTMLInputElement>("ghost").onchange = () => render(audio.currentTime);
  let jumped = false; // this run skipped or repeated a stretch: practice, which goes on no board
  const judge = createLineJudge(song.lines, song.notes, scorer);
  /** A flash on the stage: shows `text` with the CSS class `kind`, and fades it after `holdMs`. */
  const makeFlash = (id: string, holdMs: number): ((text: string, kind: string) => void) => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    return (text, kind) => {
      const el = $(id);
      el.textContent = text;
      el.className = `show ${kind}`;
      clearTimeout(timer);
      timer = setTimeout(() => el.classList.remove("show"), holdMs);
    };
  };
  const showLine = makeFlash("line-flash", 1200);
  const showNote = makeFlash("note-flash", 700);
  const flash = ({ rating }: { rating: string }): void => showLine(rating, `rating-${rating}`);
  const noteJudge = createJudgementTracker(song.notes, scorer);
  const flashNote = (judgement: Judgement): void => showNote(JUDGEMENT_LABELS[judgement], `judgement-${judgement}`);
  /** The running combo, shown once it reaches COMBO_SHOW_AT and hidden when it breaks. */
  const showCombo = (t: number): number => {
    const { combo } = comboOf(judgementsUpTo(song.notes, scorer, t));
    const el = $("combo-flash");
    el.textContent = formatCombo(combo);
    el.className = combo >= COMBO_SHOW_AT ? "show" : "";
    return combo;
  };
  let lastComboTime = 0;
  const trail = createTrail({ tolerance: scorer.options.tolerance, octaveForgiving: scorer.options.octaveForgiving });
  const showOffset = () => ($("lyrics-offset").textContent = formatOffset(clampOffset(song.lyricOffset + nudge)));
  showOffset();
  let micLatency = 0; // the capture window's own delay, known once the microphone is open
  let mic: { stop(): void | Promise<void> } | null = null;
  let singerMidi: number | null = null;
  $("lyrics-note").hidden = song.lyricsTimed;
  $("lyrics-aligned").hidden = !song.lyricsAligned;
  $("lyrics-none").hidden = song.lyricsMissing === null;
  $("lyrics-none").textContent = song.lyricsMissing;
  setupWordTiming(song.id);
  const singer = params.get("singer");
  const songTitle = song.artist ? `${song.title} - ${song.artist}` : song.title;
  $("title").textContent = singer ? `${singer} singing ${songTitle}` : songTitle;
  showCover($<HTMLImageElement>("cover"), song.coverUrl);
  audio.src = song.audioUrl;
  if (!useMock) {
    $<HTMLAnchorElement>("check-notes").href = songPage("melody", song.id);
    $<HTMLAnchorElement>("check-notes").hidden = false;
    $<HTMLAnchorElement>("compare").href = songPage("lab", song.id);
    $<HTMLAnchorElement>("compare").hidden = false;
  }
  const guideAudio = song.vocalUrl ? $<HTMLAudioElement>("guide-audio") : null;
  if (guideAudio && song.vocalUrl) guideAudio.src = song.vocalUrl;
  const levels = loadLevels(undefined, song.id);
  const follower = guideAudio ? followClock(audio, guideAudio, levels.guide > 0) : null;
  // The stem mixer: while stems are muted or soloed the backing goes quiet, whatever the sliders say.
  const rig = createStemRig({
    rows: $("stem-mixer"),
    box: $("stem-mixer-box"),
    clock: audio,
    hasVocals: guideAudio !== null,
    createAudio: () => document.createElement("audio"),
    onChange: () => applyLevels(),
  });
  const applyLevels = (): void => {
    const heard = rig.effective(levels);
    for (const name of ["music", "guide"] as const) mixer?.setLevel(name, heard[name]);
    follower?.setActive(heard.guide > 0);
  };
  // The mixer is made on the first press of Play (browsers only start audio after a click), once per page.
  let mixer: Mixer | null = null;
  const getMixer = (): Mixer => {
    if (mixer) return mixer;
    const elements = { music: audio, guide: guideAudio };
    try {
      mixer = createMixer(new AudioContext({ latencyHint: "interactive" }), elements, rig.effective(levels));
    } catch {
      mixer = createElementMixer(elements, rig.effective(levels));
    }
    rig.attach(mixer);
    return mixer;
  };
  if (tvMode) installBackingHook(window, () => mixer); // the TV page may record the song's sound with the singer
  const remember = (): void => saveLevels(levels, undefined, song.id);
  const mixMode = $<HTMLSelectElement>("mix-mode");
  const bindLevel = (id: string, name: Channel, after?: (level: number) => void): void => {
    const slider = $<HTMLInputElement>(id);
    slider.value = String(levels[name]);
    after?.(levels[name]);
    slider.oninput = () => {
      levels[name] = Number(slider.value);
      if (name === "monitor") mixer?.setLevel(name, levels[name]);
      else applyLevels();
      remember();
      mixMode.value = mixModeOf(levels);
      showVocals();
      after?.(levels[name]);
    };
  };
  /** The Vocals toggle is pressed while any of the original singer is mixed in. */
  const showVocals = (): void => $("vocals").setAttribute("aria-pressed", String(levels.guide > 0));
  let vocalsLevel = levels.guide || VOCALS_ON; // what the toggle brings back
  /** The levels were set by a button or a picker: show them on the sliders and on both controls, hear and keep them. */
  const setSongLevels = ({ music, guide }: { music: number; guide: number }): void => {
    Object.assign(levels, { music, guide });
    $<HTMLInputElement>("music-level").value = String(music);
    $<HTMLInputElement>("guide").value = String(guide);
    remember();
    applyLevels();
    mixMode.value = mixModeOf(levels);
    showVocals();
  };
  bindLevel("music-level", "music");
  bindLevel("guide", "guide", (level) => (vocalsLevel = level || vocalsLevel));
  showVocals();
  $("vocals").onclick = () => setSongLevels({ music: levels.music, guide: levels.guide > 0 ? 0 : vocalsLevel });
  mixMode.value = mixModeOf(levels);
  mixMode.onchange = () => {
    if (mixMode.value !== "custom") setSongLevels(withMixMode(levels, mixMode.value as "backing" | "vocals" | "both"));
  };
  $("mix-mode-box").hidden = !guideAudio;
  bindLevel("monitor-level", "monitor", (v) => ($("headphones").hidden = v === 0 || $("monitor-box").hidden));
  $("guide-box").hidden = !guideAudio;
  if (!useMock) void setupStems(song.id, audio, guideAudio, rig);

  let stretchReady: Promise<StretchNode> | null = null; // one shifter per page, loaded the first time it is needed
  let keyJob = 0; // only the latest key change may touch the audio: clicks can overtake a slow load
  async function applyKeyAudio(): Promise<void> {
    const mix = mixer;
    if (!mix?.canShift || !mix.context) return;
    const context = mix.context;
    const job = ++keyJob;
    if (shift === 0) {
      mix.setShifter(null);
      shiftDelay = 0;
      return;
    }
    stretchReady ??= import("../vendor/signalsmith-stretch/SignalsmithStretch.mjs").then(async ({ default: SignalsmithStretch }) => {
      const node = await SignalsmithStretch(context);
      node.start();
      return node;
    });
    const stretch = await stretchReady;
    if (job !== keyJob) return;
    stretch.schedule({ semitones: shift });
    mix.setShifter(stretch);
    const delay = await stretch.latency();
    if (job === keyJob) shiftDelay = delay;
  }
  const setKey = (next: number): void => {
    shift = clampShift(next);
    applyShift(song.notes, shift, originalPitches);
    range = pitchRange(song.notes);
    saveKey(song.id, shift);
    $("key-value").textContent = describeShift(shift);
    if (mixer && !mixer.canShift) $("status").textContent = "This browser cannot change the key of the music (no Web Audio).";
    applyKeyAudio()
      .catch((err: unknown) => ($("status").textContent = `Key change unavailable: ${describeError(err)}`))
      .finally(() => render(songTime()));
  };
  let audioDelay = loadAudioDelay(); // the singer's own setting for output delay the browser cannot see
  const songTime = () => audio.currentTime - heardDelay(shiftDelay, mixer?.context, audioDelay);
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
    fxCanvas.width = w * dpr;
    fxCanvas.height = h * dpr;
    fxCtx?.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { width: w, height: h };
  };
  // Hit effects: particles on a canvas over the roll, drawn only while some are alive (see effects.ts)
  const fxCanvas = $<HTMLCanvasElement>("fx");
  const fxCtx = fxCanvas.getContext("2d");
  /** A checkbox remembered in this browser: shown as saved, saved on every change, then `changed` runs. */
  const keptBox = (id: string, load: () => boolean, save: (on: boolean) => void, changed?: () => void): HTMLInputElement => {
    const box = $<HTMLInputElement>(id);
    box.checked = load();
    box.onchange = () => {
      save(box.checked);
      changed?.();
    };
    return box;
  };
  const effectsBox = keptBox("effects", loadEffects, saveEffects);
  const soundBox = keptBox("effects-sound", loadEffectsSound, saveEffectsSound);
  // Low motion: fewer, larger steps (see motion.ts); the system's own request for less motion stills the same things
  const lowMotionBox = keptBox("low-motion", loadLowMotion, saveLowMotion, () => render(songTime()));
  const lessMotion = (): boolean => lowMotionBox.checked || prefersReducedMotion();
  let fxAudio: AudioContext | undefined; // made at the first chime, long after the player's first click
  const effects = createEffects({
    ctx: fxCtx,
    size: () => dims,
    wanted: () => effectsBox.checked,
    reducedMotion: lessMotion,
    sound: () => soundBox.checked,
    audio: () => (typeof AudioContext === "undefined" ? undefined : (fxAudio ??= new AudioContext())),
    scale: tvMode ? TV_EFFECTS_SCALE : 1,
  });
  let lastFxMs = performance.now();
  let dims = size();
  // A parallax scene behind the notes (see backdrop.ts)
  const backdropBox = $<HTMLSelectElement>("backdrop");
  for (const { id, label } of SCENES) backdropBox.append(new Option(label, id));
  backdropBox.value = loadScene();
  const sceneFor = sceneMaker(sceneColors((token) => (typeof getComputedStyle === "function" ? getComputedStyle(document.documentElement).getPropertyValue(token) : "")));
  const scene = () => sceneFor(backdropBox.value as SceneId, dims.width, dims.height, lessMotion);
  backdropBox.onchange = () => {
    saveScene(backdropBox.value);
    render(songTime());
  };
  const practice = createPractice(scorer, song.notes, song.lines);
  const second = createSecondSinger(song.notes, { latency: () => scorer.options.latency, songTime: () => songTime(), playing: () => !audio.paused });
  /** What the singer adds to the roll at song time t: grades, their pitch trail, the best attempt's line and the dot. */
  const rollOverlay = (t: number) => {
    const behind = (dims.width * ROLL.playheadFrac) / ROLL.pxPerSec; // seconds visible left of the playhead
    const ahead = (dims.width - dims.width * ROLL.playheadFrac) / ROLL.pxPerSec;
    /** Where the runs of a pitch line lie on the roll at t. */
    const onRoll = (runs: Parameters<typeof trailPath>[0]) => trailPath(runs, t, { ...dims, ...range });
    const other = second.track();
    const others = other ? [{ midi: other.midi(), trail: onRoll(other.trail.runs(t - behind, t)) }] : [];
    if (!mic) return { others };
    const newest = trail.last();
    return {
      others,
      grades: scorer.grades(t),
      trail: onRoll(trail.runs(t - behind, t)),
      ghost: ghost && $<HTMLInputElement>("ghost").checked ? onRoll(ghostRuns(ghost.points, t - behind, t + ahead)) : undefined,
      // the dot shows the pitch in the same octave as the line, once there is a line
      singer: { midi: newest && newest.midi !== null && singerMidi !== null ? newest.midi : singerMidi },
    };
  };
  const showSecondScore = (t: number): void => {
    const other = second.track();
    $("second-score").hidden = other === null;
    if (other) setText($("second-score"), `${other.name} ${other.result(t).summary.score}`);
  };
  /** The second singer's part of the results, when they sang. */
  const showSecondResult = (): void => {
    const other = second.track();
    const sung = other?.voiced() ? other : null;
    $("second-result").textContent = sung ? `${sung.name}: ${sung.result().summary.score}` : "";
    if (sung) $("results").hidden = false;
  };
  const render = (t: number): void => {
    if (!audio.paused) {
      const lap = practice.tick(t);
      if (lap) {
        showLoop(lap);
        transport.seek(lap.seekTo);
        return;
      }
    }
    drawRoll(ctx, song.notes, t, { ...dims, range, ...rollOverlay(t), scene: scene() });
    const inLyrics = lyricTime(t, song.lyricOffset + nudge);
    view.update(inLyrics);
    showCue(song.lyricsTimed ? cueAt(song.lines, inLyrics) : null);
    setText($("time"), `${t.toFixed(1)}s`);
    showSecondScore(t);
    canvas.dataset.time = t.toFixed(2);
    if (mic && !audio.paused) {
      const finished = judge.update(t).at(-1);
      if (finished) flash(finished);
      const ended = noteJudge.update(t);
      const lastEnded = ended.at(-1);
      if (lastEnded) flashNote(lastEnded.judgement);
      if (lastEnded || t < lastComboTime) {
        const combo = showCombo(t); // a note ended, or a seek back undid some
        if (lastEnded) effects.judged(lastEnded.judgement, combo);
      }
      lastComboTime = t;
    }
    const nowMs = performance.now();
    effects.frame((nowMs - lastFxMs) / 1000);
    lastFxMs = nowMs;
    if (mic) {
      const { score } = scorer.summary(t);
      setText($("score"), String(score));
      $("score").dataset.value = String(score);
      report.score(score);
    }
  };
  window.addEventListener("resize", () => { dims = size(); render(songTime()); });
  const transport = createTransport(audio, (t) => render(t - heardDelay(shiftDelay, mixer?.context, audioDelay)), {
    gapMs: () => (lowMotionBox.checked ? LOW_MOTION_FRAME_MS : 0),
  });

  let levelSink: ((frame: Frame) => void) | null = null; // set while calibrating: receives every frame's level
  const onFrame = (frame: Frame): void => {
    const { midi } = frame;
    levelSink?.(frame);
    singerMidi = midi;
    if (debugging) {
      const { hz = null, clarity = 0, rms = 0 } = frame;
      $("pitch-debug").hidden = false;
      $("pitch-debug").textContent = `${hz === null ? "-" : hz.toFixed(1)} Hz  clarity ${clarity.toFixed(2)}  level ${rms.toFixed(3)}`;
    }
    $("pitch").textContent = midi === null ? "-" : midiName(midi);
    if (audio.paused) return;
    const at = songTime() - micLatency;
    const result = scorer.addSample(at, midi);
    trail.add(at - scorer.options.latency, midi, result);
    const sample = trail.last();
    trace.record(toTraceFrame(frame, { t: Math.round(performance.now()), source: traceSource, songTime: songTime(), shownMidi: sample?.midi ?? null, targetMidi: result?.target ?? null }));
    if (sample) recorder.add(sample.t, sample.midi);
  };
  /** After a traced run: say whether it reached the server, and offer the file either way. */
  const showTrace = (outcome: TraceOutcome | null): void => {
    if (!outcome) return;
    const { url, filename } = traceDownload(outcome.trace);
    const link = $<HTMLAnchorElement>("pitch-trace-download");
    link.href = url;
    link.download = filename;
    link.textContent = `Download pitch trace (${outcome.trace.rows.length} frames)`;
    link.hidden = false;
    $("pitch-trace-note").textContent = outcome.uploaded ? `Pitch trace uploaded (${outcome.traceId}).` : `Pitch trace not uploaded: ${outcome.error}.`;
    $("pitch-trace-note").hidden = false;
  };
  // Key suggestion: your range (held lowest and highest notes, remembered), then the key that fits it.
  const holdNote = async (prompt: string): Promise<number | null> => {
    $("status").textContent = prompt;
    const frames: (number | null)[] = [];
    levelSink = ({ midi }) => void frames.push(midi);
    await new Promise((resolve) => setTimeout(resolve, 3500));
    levelSink = null;
    return heldNote(frames);
  };
  const findRange = async (): Promise<VoiceRange | null> => {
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
  const suggestKey = async (range: VoiceRange | null): Promise<void> => {
    if (!range) return;
    const original = song.notes.map((n, i) => ({ ...n, pitch: originalPitches[i] ?? n.pitch }));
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
  const applyLatency = (seconds: number): void => { scorer.options.latency = seconds; $("latency").textContent = `${Math.round(seconds * 1000)} ms`; };
  applyLatency(scorer.options.latency);

  /** The status line for a microphone that would not start: a page without audio worklets says what to do, not what broke. */
  const micProblem = (which: string, e: unknown): string => (e instanceof MicUnsupportedError ? e.message : `${which} unavailable: ${describeError(e)}`);

  /** Give the mixer a microphone to monitor and show its Voice level; false where there is no Web Audio for it. */
  const offerMonitor = (stream: MediaStream): boolean => {
    const mix = getMixer();
    if (!mix.canMonitor) return false;
    mix.attachMic(stream);
    $("monitor-box").hidden = false;
    return true;
  };

  async function enableMic() {
    $<HTMLButtonElement>("mic").disabled = true;
    try {
      if (fakeMic) {
        mic = createFakeSinger(song.notes, songTime, onFrame);
      } else {
        const started: MicHandle = await startMic(onFrame);
        traceSource = "laptop";
        mic = started;
        micLatency = started.windowDelay;
        if (offerMonitor(started.stream)) $("headphones").hidden = levels.monitor === 0;
      }
      $<HTMLButtonElement>("mic").textContent = "Microphone on";
      $<HTMLButtonElement>("calibrate").disabled = fakeMic;
      $("score-box").hidden = false;
      render(audio.currentTime);
    } catch (e) {
      $("status").textContent = micProblem("Microphone", e);
      $<HTMLButtonElement>("mic").disabled = false;
    }
  }
  $<HTMLButtonElement>("mic").onclick = enableMic;
  /** On the TV the phone's singer is heard in the room, at the device's Voice level. */
  const playPhoneVoice = (stream: MediaStream): void => {
    if (offerMonitor(stream)) setVoiceLevel(loadVoiceLevel());
  };
  /** The monitor's slider and sound, as one: the TV's level is the device's, not the song's. */
  const setVoiceLevel = (value: number): void => {
    const slider = $<HTMLInputElement>("monitor-level");
    slider.value = String(value);
    slider.oninput?.(new Event("input"));
    if (tvMode) saveVoiceLevel(value);
  };
  // A phone's stream stands in for the microphone: same detector, plus the network delay on the latency.
  const takes = createTakeKeeper(song.id, () => signedIn !== null);
  // Over plain http the browser has no audioWorklet: say so before any phone joins, and offer the https address.
  void remoteLink({ origin: location.origin }).then((remote) => showSecureNotice("secure-note", "secure-switch", insecureNotice(window.isSecureContext, location.href, remote)));
  /** The TV page hands over (or takes back) the second singer. */
  const takeSecond = (feed: SingerFeed | null): void =>
    void second.take(feed).then(() => render(songTime()), (e: unknown) => ($("status").textContent = micProblem("Second microphone", e)));
  setupPhoneBox(async (stream, link) => {
    try {
      takes.setStream(stream);
      await mic?.stop();
      const started = await startMic(onFrame, { stream });
      if (tvMode) playPhoneVoice(stream);
      traceSource = "phone";
      mic = started;
      micLatency = started.windowDelay + ((await link?.networkDelay()) ?? 0);
      $<HTMLButtonElement>("mic").disabled = true;
      $<HTMLButtonElement>("mic").textContent = "Phone microphone on";
      $<HTMLButtonElement>("calibrate").disabled = false;
      $("score-box").hidden = false;
      render(audio.currentTime);
    } catch (e) {
      $("status").textContent = micProblem("Phone microphone", e);
    }
  }, { onSecond: takeSecond });

  $<HTMLButtonElement>("calibrate").onclick = async () => {
    if (!mic || fakeMic) return;
    $<HTMLButtonElement>("calibrate").disabled = true;
    $("status").textContent = 'Tap, clap or say "ta" on each click...';
    const frames: { t: number; rms: number }[] = [];
    levelSink = ({ rms }) => void frames.push({ t: performance.now() / 1000, rms: rms ?? 0 });
    const clicks = await playClicks();
    await new Promise((resolve) => setTimeout(resolve, ((clicks.at(-1) ?? 0) - performance.now() / 1000 + 1) * 1000));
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
    $<HTMLButtonElement>("calibrate").disabled = false;
  };

  $<HTMLInputElement>("singer").value = loadSingerName();
  $<HTMLInputElement>("singer").onchange = () => saveSingerName($<HTMLInputElement>("singer").value);
  const showBoard = (board: BoardEntry[], mine: BoardEntry | null | undefined = null): void => {
    const list = $("leaderboard");
    list.textContent = "";
    for (const entry of board.slice(0, SHOW)) {
      const li = document.createElement("li");
      li.textContent = `${entry.name}  ${entry.score}`;
      if (entry === mine) li.className = "mine";
      list.append(li);
    }
  };
  const singerVoiced = (): boolean => voicedAny(song.notes, scorer);
  const resultNow = (): SingerResult => resultOf(song.notes, scorer);
  /** What is kept of this run's result: nothing when nothing was sung. */
  const keptResult = (): ReturnType<typeof resultNow> | null => (mic && !useMock && !jumped && singerVoiced() ? resultNow() : null);
  const showResults = () => {
    if (!mic) return;
    const { summary: r, judgements, combo } = resultNow();
    $("final-score").textContent = String(r.score);
    $("judgement-tally").textContent = formatTally(judgements);
    $("combo-result").textContent = formatComboResult(combo);
    $("result-detail").textContent = formatCounts(r);
    if (jumped) showPractice();
    else keepRun(r, judgements, combo);
    renderBreakdown(breakdown(song.lines, song.notes, scorer));
    $("results").hidden = false;
    if (!tvMode) { // on the TV nobody presses anything, and its frame shows the results where they are
      $("results").scrollIntoView({ behavior: prefersReducedMotion() ? "auto" : "smooth", block: "start" });
      $("again").focus(); // Enter sings again
    }
  };
  /** A run that jumped: the boards as they were, and no word of anything saved. */
  const showPractice = (): void => {
    showBoard(loadBoard(song.id));
    $("result-badge").textContent = "Practice run (you jumped): not on the leaderboard";
    $("saved").textContent = "";
    $("board-box").hidden = true;
  };
  /** A whole run: onto this browser's board, its line kept if it is the best, and saved on the server. */
  const keepRun = (r: Summary, judgements: Tally, combo: ComboResult): void => {
    const recorded = recordScore(song.id, { name: $<HTMLInputElement>("singer").value, score: r.score, judgements, combo });
    showBoard(recorded.board, recorded.rank ? recorded.board[recorded.rank - 1] : null);
    $("result-badge").textContent = recorded.best && recorded.board.length > 1
      ? "New best for this song!"
      : recorded.personalBest ? "Your best yet!" : "";
    const kept = saveIfBest(song.id, recorder.points(), r.score);
    if (kept.saved) {
      ghost = loadGhost(song.id);
      showGhostToggle();
      $("result-detail").textContent += " - your best yet: its line is your ghost next time";
    }
    if (!useMock && !tvMode && singerVoiced()) { // nothing sung: nothing to keep; on the TV, its page keeps it
      if (signedIn) saveAndShowBoard(song.id, r, judgements, combo);
      else saveAsGuest(song.id, r, judgements, combo);
    }
  };
  // Practice: loop lyric lines, slow down.
  for (const speed of SPEEDS) $<HTMLSelectElement>("speed").append(new Option(`${Math.round(speed * 100)}%`, String(speed)));
  $<HTMLSelectElement>("speed").onchange = () => {
    audio.preservesPitch = true;
    audio.playbackRate = Number($<HTMLSelectElement>("speed").value);
  };
  const showLoop = (lap: PassResult | null): void => {
    const loop = practice.loop();
    view.lineEls.forEach((el, i) => {
      const looped = loop !== null && i >= loop.first && i <= loop.last;
      el.classList.toggle("looped", looped);
      el.setAttribute("aria-pressed", String(looped));
    });
    $("loop-clear").hidden = !loop;
    if (!loop) {
      $("loop-info").textContent = "Click a lyric line to loop it; Shift+click another to loop several.";
      return;
    }
    const info = $("loop-info");
    info.replaceChildren(`Looping ${describeLoop(loop)}`);
    if (lap) {
      const strong = document.createElement("strong");
      strong.textContent = ` - pass ${lap.pass}: ${lap.percent}% (best ${lap.best}%)`;
      info.append(strong);
    } else if (!mic) info.append(" - turn the microphone on to score each pass");
  };
  const loopLines = (index: number, { extend = false, play = false }: { extend?: boolean; play?: boolean } = {}): void => {
    if (extend && practice.loop()) practice.extend(index);
    else practice.set(loopFor(song.lines, song.notes, index));
    $("results").hidden = true;
    showLoop(null);
    const looped = practice.loop();
    if (looped) transport.seek(playFrom(looped));
    if (play) void audio.play();
  };
  /** Loop the line the event landed on (Shift: loop on to it); false when it landed on none. */
  const loopFrom = (event: MouseEvent | KeyboardEvent): boolean => {
    const line = (event.target as Element | null)?.closest<HTMLElement>(".lyric-line");
    if (line) loopLines(Number(line.dataset.index), { extend: event.shiftKey });
    return Boolean(line);
  };
  $("lyrics").addEventListener("click", loopFrom);
  $("lyrics").addEventListener("keydown", (event) => {
    if ((event.key === "Enter" || event.key === " ") && loopFrom(event)) event.preventDefault(); // space would scroll
  });
  $("loop-clear").onclick = () => {
    practice.clear();
    showLoop(null);
  };
  practiseLine = (index: number) => loopLines(index, { play: true });

  const restart = () => {
    jumped = false;
    second.reset();
    takes.discard();
    scorer.reset();
    trail.reset();
    judge.reset();
    noteJudge.reset();
    recorder.reset();
    effects.reset();
    $("combo-flash").className = "";
    $("results").hidden = true;
    transport.seek(0);
  };

  /** Back or forward through the song; the audio is the clock, so the roll, the lyrics and the guide go with it. */
  const jump = (delta: number): void => {
    const to = jumpTarget(audio.currentTime, delta, audio.duration);
    if (to === audio.currentTime) return;
    jumped = true;
    takes.discard(); // a take is laid over the song from its start: a jump would put it out of step
    if (delta < 0) scorer.forget(notesAfter(song.notes, to));
    $("results").hidden = true;
    transport.seek(to);
  };
  $("back").onclick = () => jump(-JUMP_SECONDS);
  $("forward").onclick = () => jump(JUMP_SECONDS);
  window.addEventListener("keydown", (event) => {
    const delta = JUMP_KEYS[event.key];
    // a slider, a picker or a text box uses the arrows itself
    if (delta === undefined || keyIsTaken(event, /^(input|select|textarea)$/i)) return;
    event.preventDefault();
    jump(delta);
  });

  const togglePlay = async (): Promise<void> => {
    if (!audio.paused) return audio.pause();
    await getMixer().resume();
    await applyKeyAudio().catch((err: unknown) => ($("status").textContent = `Key change unavailable: ${describeError(err)}`));
    return audio.play();
  };
  $("play").onclick = togglePlay;
  if (tvMode) {
    const page: PlayingPage = {
      playing: () => !audio.paused,
      togglePlay: () => void togglePlay(),
      jump,
      vocalsOn: () => levels.guide > 0,
      toggleVocals: () => $("vocals").click(),
      setLevel: (channel, value) => (channel === "monitor" ? setVoiceLevel(value) : setSongLevels({ music: levels.music, guide: levels.guide, [channel]: value })),
      setScene(id) {
        if (!SCENES.some((option) => option.id === id)) return false;
        backdropBox.value = id;
        backdropBox.onchange?.(new Event("change"));
        return true;
      },
    };
    installControlHook(window, (message) => applyControl(page, message));
    installSecondSingerHook(window, (feed) => void second.take(feed).then(() => render(songTime()), (e: unknown) => ($("status").textContent = micProblem("Second microphone", e))));
  }
  /** Show whether the song is playing: the Play button's label, and the mark player.css reads to put the singing first. */
  const showPlaying = (playing: boolean): void => {
    $("play").textContent = playing ? "Pause" : "Play";
    document.body.classList.toggle("singing", playing);
  };
  audio.addEventListener("play", () => {
    showPlaying(true);
    takes.begin(audio.currentTime); // a phone's stream is recorded from the start of a run
  });
  audio.addEventListener("pause", () => {
    showPlaying(false);
    void trace.finish().then(showTrace); // a trace is one stretch of playing: stopping uploads it
  });
  audio.addEventListener("ended", () => {
    showPlaying(false); // a browser pauses at the end too; this holds whichever comes first
    const loop = practice.loop();
    if (loop) {
      transport.seek(playFrom(loop)); // the loop ran to the end of the song: go round again
      return audio.play();
    }
    takes.finish().then((saved) => saved && ($("saved").textContent += " Your take was saved."));
    const kept = keptResult(); // on the TV, the TV page saves it for the turn's singers
    report.ended(mic ? scorer.summary().score : 0, kept && resultDetails(kept.summary, kept.judgements, kept.combo));
    showSecondResult();
    return showResults();
  });
  audio.addEventListener("ended", async () => {
    if (useMock || tvMode || practice.loop()) return; // a practice loop goes round again; on the TV, its page runs the queue
    const turn = await queue.list().then(({ turns }) => nextWaiting(turns), () => null);
    if (!turn) return;
    $("next-up-text").textContent = describeTurn(turn);
    $("next-up-go").onclick = startNextTurn;
    $("next-up").hidden = false;
  });
  $("restart").onclick = restart;
  const shiftLyrics = (delta: number): void => {
    nudge = clampOffset(nudge + delta);
    saveNudge(song.id, nudge);
    showOffset();
    render(audio.currentTime);
  };
  const shiftAudio = (direction: number): void => {
    audioDelay = stepAudioDelay(audioDelay, direction);
    saveAudioDelay(audioDelay);
    $("audio-delay-value").textContent = formatAudioDelay(audioDelay);
    render(songTime());
  };
  shiftAudio(0);
  $("audio-delay-less").onclick = () => shiftAudio(-1);
  $("audio-delay-more").onclick = () => shiftAudio(1);
  $("lyrics-earlier").onclick = () => shiftLyrics(-STEP);
  $("lyrics-later").onclick = () => shiftLyrics(STEP);
  $("again").onclick = () => {
    restart();
    void audio.play();
  };
  render(0);
  if (fakeMic) enableMic();
  if (tvMode) {
    document.body.classList.add("tv"); // player.html's stylesheet hides the controls nobody can reach
    if (!fakeMic && !useMock) $("phone").click(); // a singer joins by scanning its QR code
    togglePlay().catch((err: unknown) => ($("status").textContent = `Autoplay was blocked: press Play (${describeError(err)})`));
  }
}

/** Say on the page's status line what went wrong. */
const showStatusError = (err: unknown): void => {
  $("status").textContent = describeError(err);
};

/** Finish the current turn on the server, start the next and open it. */
async function startNextTurn(): Promise<void> {
  try {
    const turn = await queue.next();
    if (turn) location.href = turnUrl(turn, debugParam);
    else $("status").textContent = "Nobody is waiting in the queue.";
  } catch (err) {
    showStatusError(err);
  }
}

async function renderQueue(): Promise<void> {
  const box = $("queue-box");
  let turns;
  let host;
  try {
    ({ turns, host } = await queue.list());
  } catch (err) {
    box.hidden = false;
    $("queue-list").textContent = "";
    $("queue-error").textContent = describeQueueError(err);
    $("queue-error").hidden = false;
    $<HTMLButtonElement>("queue-start").disabled = true;
    return;
  }
  $("queue-error").hidden = true;
  const list = $("queue-list");
  list.textContent = "";
  for (const turn of turns) {
    const li = document.createElement("li");
    li.textContent = describeTurn(turn);
    if (turn.status === "singing") {
      li.className = "singing";
      li.prepend("Now: ");
    } else if (mayChange(turn, host)) {
      const controls: [string, string, () => Promise<unknown>][] = [
        ["\u2191", "Earlier", () => queue.move(turn.entry_id, -1)],
        ["\u2193", "Later", () => queue.move(turn.entry_id, 1)],
        ["\u2715", "Remove", () => queue.remove(turn.entry_id)],
      ];
      for (const [text, label, change] of controls) {
        li.append(makeButton(text, `${label}: ${describeTurn(turn)}`, () => change().catch(showStatusError))); // the event redraws
      }
    }
    list.append(li);
  }
  const waiting = nextWaiting(turns);
  $<HTMLButtonElement>("queue-start").disabled = !waiting;
  $<HTMLButtonElement>("queue-start").textContent = turns.some((t) => t.status === "singing") ? "Next turn" : "Start the first turn";
  $<HTMLButtonElement>("queue-start").onclick = startNextTurn;
  box.hidden = false;
}
const refreshQueue = inOrder(renderQueue);

/** Show the song's cover in ``img``, or hide the image (without a src: an empty one would ask for the page itself). */
function showCover(img: HTMLImageElement, url: string | null): void {
  if (url) img.src = url;
  else img.removeAttribute("src");
  img.hidden = url === null;
}

/**
 * Under a song that is not ready: what its status says (why it failed, or each step's progress), and for a failed one
 * Try again and Remove (a second press removes). `changed` lists the songs again after either.
 */
async function explainSong(li: HTMLLIElement, song: SongSummary, changed: () => Promise<void>): Promise<void> {
  li.querySelector(".song-problem")?.remove();
  const box = document.createElement("p");
  box.className = "song-problem";
  const why = document.createElement("span");
  why.className = "song-why";
  box.append(why);
  try {
    const status = await fetchStatus(song.song_id);
    why.textContent = explainStatus(status);
    if (status.status === "failed") {
      const act = (change: "retry" | "remove", done: string) => () =>
        changeSong(song.song_id, change)
          .then(() => {
            $("status").textContent = done;
            return changed();
          })
          .catch(showStatusError);
      const remove = makeButton("Remove", `Remove ${song.title}`, () => {
        if (remove.textContent !== "Remove") return act("remove", `${song.title} is removed.`)();
        remove.textContent = "Press again to remove";
      });
      box.append(" ", makeButton("Try again", `Try ${song.title} again`, act("retry", `${song.title} is queued again: it can be sung once it is ready.`)), " ", remove);
    }
  } catch (err) {
    why.textContent = describeError(err);
  }
  li.append(box);
}

function renderSongList(songs: SongSummary[], changed: () => Promise<void> = async () => {}): void {
  const ul = $("song-list");
  ul.textContent = "";
  for (const song of songs) {
    const { label, playable, badges } = describeSong(song);
    const li = document.createElement("li");
    const cover = coverUrl(song);
    if (cover) {
      const img = document.createElement("img");
      img.className = "cover";
      img.src = cover;
      img.alt = "";
      img.loading = "lazy";
      li.append(img);
    }
    if (playable) {
      const a = document.createElement("a");
      a.href = `?id=${encodeURIComponent(song.song_id)}${debugSuffix}`;
      a.textContent = label;
      const add = document.createElement("button");
      add.textContent = "Queue";
      add.title = "Add a turn for the singers named above (nobody named: open to anyone)";
      add.onclick = () =>
        queue
          .add(song.song_id, parseSingers($<HTMLInputElement>("queue-singer").value), { fair: $<HTMLInputElement>("queue-fair").checked })
          .catch(showStatusError); // the queue event redraws the list
      li.append(a, add);
    } else {
      li.className = "unplayable";
      li.append(label);
    }
    const starText = stars(song.difficulty);
    if (starText) {
      const rating = document.createElement("span");
      rating.className = "stars";
      rating.textContent = starText;
      rating.title = describeDifficulty(song.difficulty);
      rating.setAttribute("aria-label", rating.title);
      li.append(" ", rating);
    }
    for (const [i, text] of badges.entries()) {
      // a song that is not ready ends on its state: pressing it says why, and what can be done
      if (playable || i < badges.length - 1) li.append(makeBadge(text));
      else li.append(Object.assign(makeButton(text, `${text}: why, and what next`, () => explainSong(li, song, changed)), { className: "badge" }));
    }
    ul.append(li);
  }
  $("song-empty").hidden = songs.length > 0;
  $("song-count").textContent = songs.length ? `(${songs.length})` : "";
}

async function showSongList(): Promise<void> {
  void refreshQueue();
  queue.subscribe(() => void refreshQueue()); // every screen sees every change
  const sort = $<HTMLSelectElement>("song-sort");
  if (!sort.options.length) {
    for (const [value, text] of Object.entries(SORTS)) sort.append(new Option(text, value));
  }
  const refresh = async () => {
    const choice = { q: $<HTMLInputElement>("song-search").value, sort: sort.value };
    try {
      const songs = applyLibrary(await listSongs({ params: libraryParams(choice) }), choice);
      renderSongList(songs, refresh);
      $("song-list-box").hidden = false;
    } catch {
      /* no backend or no songs yet: ?debug has an id box */
    }
  };
  $<HTMLInputElement>("song-search").oninput = debounce(refresh, 250);
  sort.onchange = refresh;
  await refresh();
}

/** The "Get word timing" button under the lyrics: asks LRCLIB (through the server) and says what came back. It is a
 * host's tool (the server refuses anyone else), so only a host, or ?debug, sees it. */
function setupWordTiming(songId: string): void {
  $("word-timing").hidden = true;
  void accountShown.then(() => ($("word-timing").hidden = useMock || (signedIn?.host !== true && !debugging)));
  $<HTMLButtonElement>("word-timing-get").onclick = () => {
    if (signedIn?.host !== true) return showNeedHost($("word-timing-result"), needHost("get word timing"));
    $("word-timing-result").textContent = "Looking…";
    void wordTimingOutcome(songId, { host: true }).then(({ message }) => ($("word-timing-result").textContent = message));
  };
}

let signedIn: Player | null = null; // the player, once known: their results are saved on the server
let accountShown = Promise.resolve(); // settles once `signedIn` is known

/** Who is signed in, in the corner. Accounts are optional: without a backend (mock mode) nothing is asked. */
async function showAccount(): Promise<void> {
  if (useMock) {
    $("account").hidden = true;
    return;
  }
  const me = await whoAmI();
  signedIn = me;
  if (!me) return;
  $("account-link").textContent = me.name;
  $("account-link").title = "Signed in: sign out or switch";
}

async function init(): Promise<void> {
  accountShown = showAccount();
  $("status").textContent = useMock ? "Mock data mode (no backend)" : "";
  $("song-form").hidden = useMock || !debugging; // a singer picks from the song list
  const go = async () => {
    try {
      $("status").textContent = "Loading...";
      const song = await load();
      $("player").hidden = false; // must be visible before the canvas is sized
      setup(song);
      $("status").textContent = useMock ? "Mock data mode (no backend)" : "";
    } catch (e) {
      $("status").textContent = describeError(e);
    }
  };
  $("song-form").onsubmit = (e) => {
    e.preventDefault();
    void go();
  };
  if (useMock || params.get("id")) void go();
  else void showSongList();
}
if (playMode(location.search) === "party") location.replace(partyUrl(location.search));
else void init();

/** What is saved with a score besides the number: the grade counts, the longest streak, the tally and the combo. */
const resultDetails = (summary: Summary, judgements: Tally, combo: ComboResult): object => ({
  counts: summary.counts,
  best_streak: summary.bestStreak,
  judgements,
  combo,
});

/** Save a signed-in player's result and show the song's board, with them marked. */
async function saveAndShowBoard(songId: string, summary: Summary, judgements: Tally, combo: ComboResult): Promise<void> {
  try {
    const saved = await saveResult(songId, summary.score, resultDetails(summary, judgements, combo));
    $("saved").textContent = describeSaved(saved);
    const entries = await songBoard(songId);
    $("board").replaceChildren(
      ...entries.map((e) => {
        const li = document.createElement("li");
        li.textContent = `${e.name}  ${e.score}`;
        if (signedIn !== null && e.player_id === signedIn.player_id) li.className = "me";
        return li;
      }),
    );
    $("board-box").hidden = entries.length === 0;
  } catch (err) {
    $("saved").textContent = describeError(err);
  }
}

let shownCue = "";
/** The intro / instrumental-break cue above the lyrics: the next line, how long until it, then 3, 2, 1. */
function showCue(cue: CountdownCue | null): void {
  const key = cue ? `${cue.next}:${cue.seconds}:${cue.count}` : "";
  if (key === shownCue) return; // only touch the page when something changes
  shownCue = key;
  $("cue").hidden = !cue;
  if (!cue) return;
  $("cue-count").textContent = cue.count ? String(cue.count) : "";
  $("cue-text").textContent = cue.count ? `Get ready: ${cue.text}` : `Next line in ${cue.seconds} s: ${cue.text}`;
}

let practiseLine: (index: number) => void = () => {}; // set by the player: loop one line from the results screen

/** The results screen's list of lines: words, a bar and the percentage; the weakest few are marked. */
function renderBreakdown(rows: LineRow[]): void {
  const list = $("line-breakdown");
  list.replaceChildren(
    ...rows.map((row) => {
      const li = document.createElement("li");
      li.className = `rating-${row.rating}${row.weak ? " weak" : ""}`;
      const text = document.createElement("span");
      text.className = "text";
      text.textContent = row.text;
      const bar = document.createElement("span");
      bar.className = "bar";
      const fill = document.createElement("span");
      fill.style.width = `${row.percent}%`;
      bar.append(fill);
      const pct = document.createElement("span");
      pct.className = "pct";
      pct.textContent = `${row.percent}%`;
      const again = document.createElement("button");
      again.textContent = "Practise";
      again.title = "Loop this line";
      again.onclick = () => practiseLine(row.index);
      li.append(text, bar, pct, again);
      return li;
    }),
  );
}

/** A guest's result is kept under a name until they sign in and claim it (see account.html). */
async function saveAsGuest(songId: string, summary: Summary, judgements: Tally, combo: ComboResult): Promise<void> {
  const name = (prompt("Keep this score under a name (cancel to skip):", readText("karaoke.guest-name", globalThis.localStorage) ?? "") ?? "").trim();
  if (!name) return;
  try {
    writeText("karaoke.guest-name", name, globalThis.localStorage);
    await saveGuestResult(name, songId, summary.score, resultDetails(summary, judgements, combo));
    $("saved").textContent = `Saved as ${name}: sign in later to claim your scores.`;
  } catch (err) {
    $("saved").textContent = describeError(err);
  }
}

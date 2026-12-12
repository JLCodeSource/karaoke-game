// The phone's page (phone.html): one tap to start the microphone (and camera), then it stays connected to the player
// until Disconnect, which leaves the room and offers to Reconnect. The seat is kept for a while (rejoin.ts), so a closed
// tab can come back without scanning the QR code.
import { byId as $, say as note } from "./dom.js";
import { describeError } from "./errors.js";
import { pageStorage } from "./number-storage.js";
import { startMicPicker } from "./mic-picker.js";
import { createRejoinStore } from "./rejoin.js";
import { createWakeLock } from "./wake-lock.js";
import { joinAsPhone, parseJoinHash, type CameraFacing, type Join, type PhoneSession, type PhoneState, type RecordingState } from "./phone.js";

/** Why nothing is being recorded, as the TV answered the singer's request. */
const RECORD_NOTES: Partial<Record<RecordingState, string>> = {
  "needs-account": "Nothing is being recorded: a video is kept only when you queue the song yourself, signed in, with your own name among its singers.",
  "needs-host": "Nothing is being recorded: a host must be signed in on the TV to keep a video.",
};

const MESSAGES: Record<PhoneState, string> = {
  waiting: "Connecting to the player...",
  connected: "Connected: your voice is going to the player. Keep this page open.",
  left: "The player left. Reconnecting when it is back.",
  closed: "Disconnected from the game.",
  refused: "This link has expired. Scan the QR code on the player again.",
  taken: "Another phone is already connected to this player.",
  reconnecting: "Connection lost. Reconnecting...",
  released: "Your turn is over: the TV has moved on to the next singer. Thanks for singing!",
};

/** The line under the heading, and the state it marks (`data-state`), which the page's colours follow. */
function say(text: string, state: PhoneState | "ready" | "stopped" | "failed"): void {
  $("status").textContent = text;
  $("status").dataset["state"] = state;
}

/** The page's `localStorage`, or null where a browser blocks it. */
const rejoin = createRejoinStore(pageStorage("localStorage"));

/** Stop the microphone and leave the room, if this page has joined one (set once it can). */
let leave = (): boolean => false;
$("disconnect").onclick = () => {
  if (!leave()) location.assign("/"); // nothing to come back to: the app's home page, where a laptop used as a mic came from
};

const scanned = parseJoinHash(location.hash);
const join = scanned ?? rejoin.load();
if (!join) {
  $("status").textContent = "This link is missing its code. Scan the QR code on the player.";
} else if (!navigator.mediaDevices?.getUserMedia) {
  $("status").textContent = "This page needs HTTPS to use the microphone (see docs/https.md).";
} else {
  $("start-box").hidden = false;
  if (!scanned) $("start-mic").textContent = "Reconnect";
  say(scanned ? "Tap Start microphone to sing through this phone." : "Tap Reconnect to sing through this phone again.", "ready");
  let link: PhoneSession | null = null;
  const wake = createWakeLock((text) => note("wake-note", text), $<HTMLVideoElement>("wake-video"));
  let facing: CameraFacing = "user";
  let cameraOn = false;
  let wanted = false; // the singer has asked for this performance to be recorded (the TV confirms with "on")
  let asked: RecordingState = "off"; // what the TV last said
  const showRecording = (): void => {
    $("record-box").hidden = !(cameraOn && link); // a recording is a video: there is nothing to record without the camera
    $("record-toggle").textContent = wanted ? "Stop recording" : "Record this performance";
    note("record-badge", asked === "on" ? "\u25CF Recording this performance: your camera, your voice and the song are being kept for your account." : null);
    note("record-note", RECORD_NOTES[asked] ?? null);
  };
  const heard = (state: RecordingState): void => {
    asked = state;
    wanted = state === "on";
    showRecording();
  };
  const withdraw = (): void => {
    if (wanted) link?.setRecording(false);
    heard("off");
  };
  const showCamera = (): void => {
    $("camera-toggle").textContent = cameraOn ? "Turn camera off" : "Turn camera on";
    $("camera-flip").textContent = facing === "user" ? "Use back camera" : "Use front camera";
    const preview = $<HTMLVideoElement>("preview");
    preview.hidden = !cameraOn;
    preview.srcObject = cameraOn && link ? link.stream : null;
    if (cameraOn) void preview.play();
    showRecording();
  };
  /** Switch the camera (on or off, front or back); a camera that cannot start is explained and left off. */
  const setCamera = async (on: boolean, to: CameraFacing): Promise<void> => {
    note("camera-note", null);
    try {
      await link?.setCamera(on, to);
      cameraOn = on;
      facing = to;
      if (!on) withdraw(); // no camera, no video: the say-so ends with it
    } catch (e) {
      note("camera-note", `Could not start the camera: ${describeError(e)}`);
    }
    showCamera();
  };
  let closeMics = (): void => {};
  let session = 0; // counts the links started and stopped: a stopped link's late reports are not news
  let joined: Join = ""; // how this phone has joined the turn (the buttons say so)
  const showJoin = (how: Join): void => {
    joined = how;
    $("join-duet").setAttribute("aria-pressed", String(how === "duet"));
    $("join-compete").setAttribute("aria-pressed", String(how === "compete"));
  };
  /** Microphone, camera and screen lock off, saying why; `startAgain` offers Start microphone once more. */
  const finish = (message: string, startAgain: boolean): void => {
    session++;
    closeMics();
    link?.stop();
    heard("off");
    void wake.release();
    $("stop").hidden = true;
    $("level").hidden = true;
    showJoin("");
    $("join-box").hidden = true;
    cameraOn = false;
    $("camera-box").hidden = true;
    note("camera-note", null);
    link = null;
    showCamera();
    say(message, startAgain ? "stopped" : "released");
    $("start-box").hidden = !startAgain;
  };
  /** Say where the connection stands; released means the TV has moved on to the next singer, so this turn is over. */
  const showState = (state: PhoneState): void => {
    if (state === "released" || state === "refused" || state === "taken") return finish(MESSAGES[state], false);
    say(MESSAGES[state], state);
  };
  /** After Disconnect there is nothing to disconnect, and a way back to the app instead. */
  const showLeft = (left: boolean): void => {
    $("disconnect").hidden = left;
    $("home-link").hidden = !left;
  };
  const start = async (): Promise<void> => {
    $("start-box").hidden = true;
    showLeft(false);
    const mine = ++session;
    const current = (): boolean => mine === session;
    try {
      link = await joinAsPhone({
        room: join.room,
        token: join.token,
        rejoin,
        onState: (state) => current() && showState(state),
        onRecording: (state) => current() && heard(state),
      });
    } catch (e) {
      say(`Could not use the microphone: ${describeError(e)}`, "failed");
      $("start-box").hidden = false;
      return;
    }
    $("stop").hidden = false;
    void wake.keep();
    cameraOn = false;
    $("camera-box").hidden = false;
    $("join-box").hidden = false;
    showCamera();
    meter(link.stream);
    if ("enumerateDevices" in navigator.mediaDevices) closeMics = listMicrophones(link);
  };
  $("start-mic").onclick = start;
  $("record-toggle").onclick = () => {
    wanted = !wanted;
    link?.setRecording(wanted, $<HTMLInputElement>("record-overlay").checked);
    showRecording();
  };
  $("camera-toggle").onclick = () => setCamera(!cameraOn, facing);
  $("camera-flip").onclick = () => {
    const to: CameraFacing = facing === "user" ? "environment" : "user";
    if (cameraOn) return setCamera(true, to);
    facing = to; // the camera is off: only choose which one to start next
    showCamera();
  };
  const joining = (how: "duet" | "compete") => () => {
    joined = joined === how ? "" : how;
    link?.setJoin(joined);
    showJoin(joined);
  };
  $("join-duet").onclick = joining("duet");
  $("join-compete").onclick = joining("compete");
  $("stop").onclick = () => finish("Stopped.", true);
  leave = () => {
    if (!link) return false;
    finish("Disconnected.", true);
    $("start-mic").textContent = "Reconnect";
    showLeft(true);
    return true;
  };
}

/** The microphone list for a joined phone; returns how to put it away. */
function listMicrophones(link: PhoneSession): () => void {
  return startMicPicker({
    mediaDevices: navigator.mediaDevices,
    stream: link.stream,
    use: (deviceId) => link.setMicrophone(deviceId),
    box: $("mic-box"),
    select: $<HTMLSelectElement>("mic-select"),
    note: $("mic-note"),
    onSwitched: () => meter(link.stream), // an audio context hears the track it started with
  });
}

let metering = 0; // only the newest meter draws

/** A small level bar, so the singer sees the phone hears them. */
function meter(stream: MediaStream): void {
  const context = new AudioContext();
  const analyser = context.createAnalyser();
  context.createMediaStreamSource(stream).connect(analyser);
  const samples = new Float32Array(analyser.fftSize);
  $("level").hidden = false;
  const mine = ++metering;
  const tick = () => {
    analyser.getFloatTimeDomainData(samples);
    const rms = Math.sqrt(samples.reduce((sum, x) => sum + x * x, 0) / samples.length);
    const percent = Math.min(100, rms * 400);
    ($("level").firstElementChild as HTMLElement).style.width = `${percent}%`;
    $("level").setAttribute("aria-valuenow", String(Math.round(percent)));
    if (!$("level").hidden && mine === metering) requestAnimationFrame(tick);
    else void context.close();
  };
  tick();
}

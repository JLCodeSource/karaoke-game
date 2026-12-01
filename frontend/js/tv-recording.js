// Keeping a performance as one video, made on the TV page: the singer's camera, their voice and the backing track, with
// the lyrics and score on top when the singer asked. See tv-recording.test.ts for how the parts come together.
import { createRecorder, uploadRecording } from "./recordings.js";
export const FRAME_WIDTH = 960;
export const FRAME_HEIGHT = 540;
export const FRAME_RATE = 24;
export const VIDEO_BITS_PER_SECOND = 1_500_000;
function defaultAudio() {
    const context = new AudioContext();
    return {
        createMediaStreamSource(stream) {
            const source = context.createMediaStreamSource(stream);
            return { connect: (to) => void source.connect(to) };
        },
        createMediaStreamDestination: () => context.createMediaStreamDestination(),
        close: () => context.close(),
    };
}
const OVERLAY_SHARE = 0.4; // the most of the picture the lyrics and score may cover, from the bottom
const defaultCanvas = () => document.createElement("canvas");
function defaultVideo(stream) {
    const video = document.createElement("video");
    video.muted = true; // the voice reaches the recording through the audio graph, never through this element
    video.playsInline = true;
    video.srcObject = stream;
    return video;
}
/** Draw `image` over the frame's whole width at the bottom, as tall as its own shape asks but no more than the share. */
function drawOverlay(ctx, image) {
    const { width = 0, height = 0 } = image;
    const tall = width > 0 && height > 0 ? Math.min(FRAME_HEIGHT * OVERLAY_SHARE, (FRAME_WIDTH * height) / width) : FRAME_HEIGHT * OVERLAY_SHARE;
    ctx.drawImage(image, 0, FRAME_HEIGHT - tall, FRAME_WIDTH, tall);
}
/** The camera fills the frame (cropped, never stretched). */
function drawCamera(ctx, video) {
    ctx.fillStyle = "#000";
    ctx.fillRect(0, 0, FRAME_WIDTH, FRAME_HEIGHT);
    if (video.videoWidth === 0 || video.videoHeight === 0)
        return; // no picture yet
    const scale = Math.max(FRAME_WIDTH / video.videoWidth, FRAME_HEIGHT / video.videoHeight);
    const w = video.videoWidth * scale;
    const h = video.videoHeight * scale;
    ctx.drawImage(video, (FRAME_WIDTH - w) / 2, (FRAME_HEIGHT - h) / 2, w, h);
}
/**
 * One video of a performance, made in the browser with nothing for the server to re-encode. The singer's camera is drawn
 * on a canvas (with the player's lyrics and score over it when asked); the canvas's picture and one mix of the singer's
 * voice and the backing go to a single MediaRecorder. Canvas and Web Audio mixing work the same in Chrome and Firefox,
 * which recording the separate streams would not (a stream's tracks cannot be burned into one picture, and a recorder
 * given two audio tracks keeps only the first).
 */
export function createPerformanceRecorder(parts, env = {}) {
    const { RecorderImpl, makeCanvas = defaultCanvas, makeVideo = defaultVideo, makeAudio = defaultAudio, makeStream = (tracks) => new MediaStream(tracks), setTimer = (fn, ms) => setInterval(fn, ms), clearTimer = (handle) => clearInterval(handle), } = env;
    let stop = async () => {
        throw new Error("The recording has not started");
    };
    return {
        async start() {
            const canvas = makeCanvas();
            canvas.width = FRAME_WIDTH;
            canvas.height = FRAME_HEIGHT;
            const ctx = canvas.getContext("2d");
            if (!ctx)
                throw new Error("This browser cannot draw the recording (no 2D canvas).");
            const camera = makeVideo(makeStream(parts.singer.getVideoTracks()));
            await camera.play();
            const audio = makeAudio();
            const mix = audio.createMediaStreamDestination();
            for (const stream of [parts.singer, parts.backing]) {
                if (stream && stream.getAudioTracks().length > 0)
                    audio.createMediaStreamSource(stream).connect(mix);
            }
            const picture = canvas.captureStream(FRAME_RATE);
            const recorder = createRecorder(makeStream([...picture.getVideoTracks(), ...mix.stream.getAudioTracks()]), {
                video: true,
                videoBitsPerSecond: VIDEO_BITS_PER_SECOND,
                ...(RecorderImpl ? { RecorderImpl } : {}),
            });
            const draw = () => {
                drawCamera(ctx, camera);
                const overlay = parts.overlay?.();
                if (overlay)
                    drawOverlay(ctx, overlay);
            };
            const timer = setTimer(draw, Math.round(1000 / FRAME_RATE));
            recorder.start();
            stop = async () => {
                clearTimer(timer);
                const take = await recorder.stop();
                picture.getTracks().forEach((track) => track.stop());
                camera.pause();
                await audio.close();
                return { blob: take.blob, offsetMs: 0 }; // the backing is in the video itself: nothing to line up
            };
        },
        stop: () => stop(),
    };
}
export function createPerformanceKeeper({ signedIn, backing, overlay, onState, compose = createPerformanceRecorder, upload = uploadRecording }) {
    let songId = null;
    let stream = null;
    let consent = null;
    let state = "off";
    let recorder = null;
    let songPlaying = false; // the song of this turn has begun (the singer may join, and agree, after that)
    const set = (next) => {
        if (next === state)
            return;
        state = next;
        onState(next);
    };
    /** Stop a recording in progress and throw it away, and take the singer's say-so back. */
    const abandon = () => {
        recorder?.stop().catch(() => { });
        recorder = null;
        consent = null;
        set("off");
    };
    return {
        turn(next) {
            abandon();
            songPlaying = false;
            songId = next;
        },
        singer(next) {
            stream = next;
            if (next && consent && songPlaying)
                void this.playing(); // the camera came after the say-so
        },
        async request(request) {
            if (!request.on) {
                abandon();
            }
            else if (await signedIn()) {
                consent = request;
                set("on");
                if (songPlaying)
                    await this.playing(); // agreed once the song was going: from now on
            }
            else {
                consent = null;
                set("needs-account");
            }
            return state;
        },
        async playing() {
            songPlaying = true;
            if (!consent || !stream || recorder || songId === null || stream.getVideoTracks().length === 0)
                return;
            const made = compose({ singer: stream, backing: backing(), overlay: consent.overlay ? overlay : null });
            recorder = made;
            try {
                await made.start();
            }
            catch {
                if (recorder === made)
                    recorder = null;
                abandon(); // it did not start: the phone must not go on saying it is recording
            }
        },
        async ended() {
            const made = recorder;
            const song = songId;
            songPlaying = false;
            recorder = null;
            consent = null;
            set("off");
            if (!made || song === null)
                return null;
            try {
                const { blob, offsetMs } = await made.stop();
                return await upload(song, blob, { video: true, offsetMs });
            }
            catch {
                return null; // the score is saved either way; a missing video is not worth an error
            }
        },
        state: () => state,
    };
}

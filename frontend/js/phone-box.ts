// The player's "Use phone" box: shows the QR code, and hands the phone's stream to `onStream(stream, link)`.
import { framing } from "./framing.js";
import { byId as $ } from "./dom.js";
import { showQr } from "./qr-svg.js";
import { describeError } from "./errors.js";
import { installRecordingStateHook, tvRecordingRequester, tvRoomKeeper, tvVideoPublisher, type RoomKeeper } from "./tv-bridge.js";
import type { SingerFeed } from "./second-singer.js";
import { CLOSE_NO_ROOM, followTracks, openPhoneLink, type LinkHealth, type LinkState, type PhoneLink, type RecordingRequest, type RecordingState } from "./phone.js";

const STATES: Record<LinkState, string> = {
  waiting: "Scan with your phone's camera, then tap Start microphone.",
  connected: "Phone connected.",
  left: "Phone disconnected. Scan again to reconnect.",
};

/** What the player says while the phone's media is not arriving, and once it is again. */
const HEALTH: Record<LinkHealth, string> = {
  reconnecting: "Reconnecting to the phone...",
  back: "Phone connected.",
};

/** `hook(search, parent)` for this page's player: one of tv-bridge's ways to the TV page that frames it, if any. */
const fromFramingTv = <T>(hook: (search: string, parent: object | null) => T | undefined): T | undefined => {
  if (typeof window === "undefined") return undefined;
  const { search, parent } = framing();
  return hook(search, parent);
};

export interface PhoneBoxOptions {
  /** Where the night's phone room is kept between turns. Default: the TV page that frames this player, if any. */
  rooms?: RoomKeeper;
  /** Ask the TV page to record the performance; where recording stands after that. Default: the TV page that frames this player. */
  requestRecording?: (request: RecordingRequest) => Promise<RecordingState>;
  /** Where the phone's video goes (the TV page); null withdraws it. Default: the TV page that frames this player, if any. */
  publishVideo?: (stream: MediaStream | null) => void;
  /** A stream of just these tracks (default `new MediaStream(tracks)`). */
  makeStream?: (tracks: MediaStreamTrack[]) => MediaStream;
  /** A second singer's sound, from a TV page that holds their call (null: they have gone). */
  onSecond?: (feed: SingerFeed | null) => void;
}

export function setupPhoneBox(
  onStream: (stream: MediaStream, link: PhoneLink | null) => void,
  {
    publishVideo = fromFramingTv(tvVideoPublisher),
    requestRecording = fromFramingTv(tvRecordingRequester),
    rooms = fromFramingTv(tvRoomKeeper),
    makeStream = (tracks) => new MediaStream(tracks),
    onSecond,
  }: PhoneBoxOptions = {},
): void {
  let link: PhoneLink | null = null;
  let wanted = rooms?.code().show ?? false; // on the TV: someone asked for a mic code (otherwise the code stays off the screen)
  let joined = false; // a phone is in the room as the mic
  const forwarded = new WeakSet<MediaStream>(); // streams the app has been handed
  const button = $<HTMLButtonElement>("phone");
  /** Ask the TV page to record (or stop) and tell the phone where that leaves it; without a TV page nothing is recorded. */
  const answerRecording = async (request: RecordingRequest): Promise<void> => {
    link?.recordingState((await requestRecording?.(request)) ?? "off");
  };
  // the TV page tells the phone, through the player, when recording starts or stops of itself (the performance ended)
  if (typeof window !== "undefined") installRecordingStateHook(window, (state) => link?.recordingState(state));
  /** The join code shows where there is one to show: always in a player of its own, on the TV only while asked for and unused. */
  const drawBox = (): void => {
    $("phone-box").hidden = link === null || (rooms !== undefined && (!wanted || joined));
  };
  /** A phone joined (or left) the room: the TV page hears of it, and a code that was used goes. */
  const phone = (on: boolean): void => {
    if (joined === on) return;
    joined = on;
    if (on) wanted = false;
    rooms?.joined(on);
    drawBox();
  };
  /** Show the stream's video where it goes: the TV page when there is one, else the small preview here. */
  const showVideo = (stream: MediaStream | null): void => {
    const hasVideo = (stream?.getVideoTracks().length ?? 0) > 0;
    const video = $<HTMLVideoElement>("phone-video");
    video.srcObject = stream;
    video.hidden = publishVideo !== undefined || !hasVideo;
    publishVideo?.(hasVideo ? stream : null);
    if (hasVideo && !video.hidden) video.play().catch(() => {});
  };
  /** Let go of the night's room and whoever is in it, and open a fresh one. */
  const startOver = async (): Promise<void> => {
    rooms?.set(null);
    link?.stop();
    link = null;
    joined = false;
    await open();
  };
  /** Join the night's room, or open one (and keep it for the next turn). */
  const open = async (): Promise<void> => {
    try {
      const room = rooms?.get() ?? undefined;
      const release = room !== undefined && (rooms?.handover() ?? false); // a new singer: the last one's phone goes
      // the TV page holds the room and the call; a player of its own opens them itself
      link = await (rooms?.link ?? openPhoneLink)({
        ...(room ? { room } : {}),
        ...(onSecond ? { onSecond } : {}),
        release,
        onClosed: (code) => {
          if (code === CLOSE_NO_ROOM && room) void startOver(); // the night's room has ended: a fresh one, which the next turns join
        },
        onRecordingRequest: (request) => void answerRecording(request),
        onState: (state) => {
          $("phone-status").textContent = STATES[state];
          if (state === "left") showVideo(null);
          if (state !== "waiting") phone(state === "connected");
        },
        onHealth: (health) => {
          $("phone-status").textContent = HEALTH[health];
          rooms?.health(health); // the TV page says it too: on the TV the player's box is hidden
        },
        onStream: followTracks((stream) => {
          showVideo(stream);
          // The app records and scores this stream: it gets the sound only, so the video can never be recorded by it.
          if (!forwarded.has(stream) && stream.getAudioTracks().length > 0) {
            forwarded.add(stream);
            onStream(makeStream(stream.getAudioTracks()), link);
          }
        }),
      });
      rooms?.set(link.room);
      showQr($("phone-qr"), link.qrSvg);
      $("phone-link").textContent = link.joinUrl.split("#")[0] ?? "";
      drawBox();
    } catch (e) {
      $("status").textContent = describeError(e);
      button.disabled = false;
    }
  };
  /** The TV page asks for a mic code (a fresh one: another room, and whoever was in the old one is let go) or takes it away. */
  rooms?.onCode(async (code) => {
    wanted = code.show;
    if (code.show && code.fresh && link) await startOver();
    drawBox();
  });
  button.onclick = async () => {
    if (link) return;
    button.disabled = true;
    await open();
  };
}

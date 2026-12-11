// The TV page's hold on the night's phone room: each turn's player in the frame gets a link to it that behaves like
// the one a player of its own opens (phone.ts), while the room and the call with the phone stay with this page.
import type { openPhoneLink, PhoneLink } from "./phone.js";
import type { SingerFeed } from "./second-singer.js";
import { openRoomClient, type RoomClientOptions, type RoomClient, type SeatEvent } from "./room-client.js";

export type LinkRequest = Pick<Parameters<typeof openPhoneLink>[0], "room" | "release" | "onStream" | "onState" | "onHealth" | "onRecordingRequest" | "onClosed"> & {
  /** The turn's second singer, as their phone's sound arrives; null when there is none any more. */
  onSecond?: (feed: SingerFeed | null) => void;
};

/** A link for each turn's player, and the TV page's say on who the turn's singers are. */
export type TvRoom = ((request: LinkRequest) => Promise<PhoneLink>) & { singers(names: readonly string[]): void };

export interface TvRoomOptions {
  openClient?: (options: RoomClientOptions) => Promise<RoomClient>;
  makeStream?: (tracks: MediaStreamTrack[]) => MediaStream;
}

/** The link of the turn's player, and the stream it was last handed (`sound`: the seat's audio that stream carries). */
interface Player {
  request: LinkRequest;
  sound: MediaStream | null;
  media: MediaStream | null;
}

export function createTvRoom({ openClient = openRoomClient, makeStream = (tracks) => new MediaStream(tracks) }: TvRoomOptions = {}): TvRoom {
  let client: RoomClient | null = null;
  let player: Player | null = null; // only the latest player hears the room
  let connected = false;
  let lost = false; // a connected phone has gone: say when it is back
  let opening: Promise<unknown> = Promise.resolve(); // one player at a time

  const tell = (say: (request: LinkRequest) => void): void => {
    try {
      if (player) say(player.request);
    } catch {
      player = null; // that player's page is gone: the next one opens its own link
    }
  };
  /** Hand the player the phone's sound and picture as one stream, a new one only when the sound is. */
  const hand = (): void => {
    const seat = client?.seats()[0];
    if (!player || !seat) return;
    const tracks = [...(seat.audio?.getTracks() ?? []), ...(seat.camera?.getTracks() ?? [])];
    if (!player.media && !tracks.length) return;
    if (!player.media || player.sound !== seat.audio) {
      player.media = makeStream(tracks);
      player.sound = seat.audio;
    } else {
      const held = player.media.getTracks();
      held.filter((track) => !tracks.includes(track)).forEach((track) => player?.media?.removeTrack(track));
      tracks.filter((track) => !held.includes(track)).forEach((track) => player?.media?.addTrack(track));
    }
    const media = player.media;
    tell((request) => request.onStream(media));
  };
  const hear = (event: SeatEvent): void => {
    if (event.type === "seat-joined") tell((request) => request.onState("waiting"));
    else if (event.type === "seat-changed") hand();
    else if (event.type === "seat-health") tell((request) => request.onHealth?.(event.health));
    else if (event.type === "seat-connected") {
      connected = true;
      if (lost) tell((request) => request.onHealth?.("back"));
      lost = false;
      tell((request) => request.onState("connected"));
    } else {
      if (connected) {
        lost = true;
        tell((request) => request.onHealth?.("reconnecting"));
      }
      connected = false;
      tell((request) => request.onState("left"));
    }
  };
  /** The room the player asked for: the one held, or another (none held yet, or the player wants a fresh one). */
  const roomFor = async ({ room, release }: LinkRequest): Promise<RoomClient> => {
    if (client && room?.room === client.room.room) {
      if (release) client.release();
    } else {
      client?.stop();
      client = null;
      const opened = await openClient({ ...(room ? { room } : {}), onClosed: (code) => tell((request) => request.onClosed?.(code)) });
      opened.subscribe(hear);
      opened.onRecordingRequest((_seatId, asked) => tell((request) => request.onRecordingRequest?.(asked)));
      client = opened;
    }
    if (release || room?.room !== client.room.room) connected = lost = false;
    return client;
  };
  /** Tell a new player what is already there: the phone that stayed from the last turn. */
  const catchUp = (held: RoomClient, mine: Player): void => {
    if (player !== mine || !held.seats().length) return;
    tell((to) => to.onState(connected ? "connected" : "waiting"));
    hand();
  };
  const open = async (request: LinkRequest): Promise<PhoneLink> => {
    player = null; // the last player hears nothing of what this one asks
    const held = await roomFor(request);
    const mine: Player = { request, sound: null, media: null };
    player = mine;
    setTimeout(() => catchUp(held, mine)); // once the player has its link in hand
    const seatId = (): string | undefined => held.seats()[0]?.id;
    return {
      room: held.room,
      joinUrl: held.room.joinUrl,
      qrSvg: held.room.qrSvg,
      networkDelay: async () => held.networkDelay(seatId() ?? ""),
      recordingState: (state) => {
        const id = seatId();
        if (id) held.recordingState(id, state);
      },
      stop: () => {
        if (player === mine) player = null;
      },
    };
  };
  const link = (request: LinkRequest): Promise<PhoneLink> => {
    const opened = opening.then(() => open(request));
    opening = opened.catch(() => {}); // a room that failed to open does not block the next player
    return opened;
  };
  return Object.assign(link, { singers: (_names: readonly string[]) => {} });
}

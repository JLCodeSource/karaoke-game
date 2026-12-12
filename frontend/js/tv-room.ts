// The TV page's hold on the night's phone room: each turn's player in the frame gets a link to it that behaves like
// the one a player of its own opens (phone.ts), while the room and the call with the phone stay with this page.
import type { openPhoneLink, PhoneLink } from "./phone.js";
import type { Join } from "./phone.js";
import type { SingerFeed } from "./second-singer.js";
import { defaultFetch } from "./http.js";
import { fetchJoinCode, type JoinCode } from "./join-code.js";
import { openRoomClient, singerSeats, type Seat, type RoomClientOptions, type RoomClient, type SeatEvent } from "./room-client.js";

export type LinkRequest = Pick<Parameters<typeof openPhoneLink>[0], "room" | "release" | "onStream" | "onState" | "onHealth" | "onRecordingRequest" | "onClosed"> & {
  /** The turn's second singer, as their phone's sound arrives; null when there is none any more. */
  onSecond?: (feed: SingerFeed | null) => void;
};

/** A link for each turn's player, and the TV page's say on who the turn's singers are. */
export type TvRoom = ((request: LinkRequest) => Promise<PhoneLink>) & {
  singers(names: readonly string[]): void;
  /** The room's join code for a singer's name: their phone opens with it filled in. */
  joinCode(singer: string): Promise<JoinCode>;
  /** Hear how many of the turn's singers have a microphone connected, as that changes. */
  onMics(listen: (ready: number) => void): void;
  /** Let the last singer's phones go now, before the next player asks. */
  release(): void;
};

export interface TvRoomOptions {
  openClient?: (options: RoomClientOptions) => Promise<RoomClient>;
  makeStream?: (tracks: MediaStreamTrack[]) => MediaStream;
  fetchImpl?: typeof fetch;
}

/** The link of the turn's player, and the stream it was last handed (`sound`: the seat's audio that stream carries). */
interface Player {
  request: LinkRequest;
  sound: MediaStream | null;
  media: MediaStream | null;
  /** The second singer's sound as the player was last told of it, null for none. */
  second: MediaStream | null;
  /** How that second singer joined, as the player was last told. */
  secondJoin: Join;
}

/** A phone with its mic on that joined the turn though the turn does not name it, other than the first singer's. */
const joinedSeat = (seats: readonly Seat[], chosen: readonly (Seat | null)[], first: Seat | undefined): Seat | undefined =>
  seats.find((seat) => seat.mic && seat.join !== "" && seat !== first && !chosen.includes(seat));

export function createTvRoom({ openClient = openRoomClient, makeStream = (tracks) => new MediaStream(tracks), fetchImpl = defaultFetch }: TvRoomOptions = {}): TvRoom {
  let client: RoomClient | null = null;
  let player: Player | null = null; // only the latest player hears the room
  let singers: readonly string[] = []; // who the turn on stage is for
  let primaryId: string | null = null; // the seat the player's own stream, status and recording are about
  const connected = new Set<string>(); // seats whose call has connected
  let seconds = 0; // only the latest word on the second singer is passed on
  let lost = false; // a connected phone has gone: say when it is back
  let opening: Promise<unknown> = Promise.resolve(); // one player at a time

  let mics: (ready: number) => void = () => {};
  /** How many of the turn's singers have a connected microphone. */
  const countMics = (): void => mics(singerSeats(client?.seats() ?? [], singers).filter((seat) => seat && connected.has(seat.id)).length);

  const tell = (say: (request: LinkRequest) => void): void => {
    try {
      if (player) say(player.request);
    } catch {
      player = null; // that player's page is gone: the next one opens its own link
    }
  };
  /** Who sings which part: by the turn's names, else in the order the phones joined. */
  const roles = (): { first: Seat | undefined; second: Seat | null; name: string } => {
    const seats = client?.seats() ?? [];
    const chosen = singerSeats(seats, singers);
    const first = chosen[0] ?? seats[0];
    const second = chosen.find((seat) => seat !== null && seat !== first) ?? joinedSeat(seats, chosen, first) ?? null;
    primaryId = first?.id ?? null;
    return { first, second, name: second ? singers[chosen.indexOf(second)] || second.name || "Singer 2" : "" };
  };
  /** Tell the player of the second singer's sound when it is a new one, or gone, or when they say how they joined. */
  const handSecond = (): void => {
    const to = player;
    const { second, name } = roles();
    const audio = second?.audio ?? null;
    const join = second?.join ?? "";
    const unchanged = to?.second === audio && (!audio || to.secondJoin === join); // no sound, nothing to say about how
    if (!to || unchanged) return;
    to.second = audio;
    to.secondJoin = join;
    const mine = ++seconds;
    if (!second || !audio) return tell((request) => request.onSecond?.(null));
    void client?.networkDelay(second.id).then((delay) => {
      if (mine === seconds && player === to) tell((request) => request.onSecond?.({ name, audio, delay, join }));
    });
  };
  /** The seats or their names changed: the player may have a different singer, or one more, or one less. */
  const recast = (): void => {
    hand();
    handSecond();
  };
  /** Hand the player the phone's sound and picture as one stream, a new one only when the sound is. */
  const hand = (): void => {
    const seat = roles().first;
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
    const was = primaryId;
    const { first } = roles();
    const mine = event.seat.id === (event.type === "seat-left" ? was : first?.id);
    if (event.type === "seat-connected") connected.add(event.seat.id);
    if (event.type === "seat-left") {
      if (mine && connected.has(event.seat.id)) {
        lost = true;
        tell((request) => request.onHealth?.("reconnecting"));
      }
      connected.delete(event.seat.id);
      if (mine) tell((request) => request.onState("left"));
    } else if (mine) {
      if (event.type === "seat-joined") tell((request) => request.onState("waiting"));
      else if (event.type === "seat-health") tell((request) => request.onHealth?.(event.health));
      else if (event.type === "seat-connected") {
        if (lost) tell((request) => request.onHealth?.("back"));
        lost = false;
        tell((request) => request.onState("connected"));
      }
    }
    // a connection or its health changes nothing of who sings what
    if (event.type !== "seat-connected" && event.type !== "seat-health") recast();
    countMics();
  };
  /** A room freed of its phones, or another room: no call is up, and none is being waited for. */
  const forgetCalls = (): void => {
    connected.clear();
    lost = false;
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
    if (release || room?.room !== client.room.room) forgetCalls();
    return client;
  };
  /** Tell a new player what is already there: the phone that stayed from the last turn. */
  const catchUp = (held: RoomClient, mine: Player): void => {
    if (player !== mine || !held.seats().length) return;
    const { first } = roles();
    tell((to) => to.onState(first && connected.has(first.id) ? "connected" : "waiting"));
    recast();
  };
  const open = async (request: LinkRequest): Promise<PhoneLink> => {
    player = null; // the last player hears nothing of what this one asks
    const held = await roomFor(request);
    const mine: Player = { request, sound: null, media: null, second: null, secondJoin: "" };
    player = mine;
    setTimeout(() => catchUp(held, mine)); // once the player has its link in hand
    const seatId = (): string | undefined => roles().first?.id;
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
  return Object.assign(link, {
    onMics(listen: (ready: number) => void): void {
      mics = listen;
    },
    release(): void {
      client?.release();
      forgetCalls();
      countMics();
    },
    async joinCode(singer: string): Promise<JoinCode> {
      if (!client) throw new Error("No phone room yet: it opens with the first turn");
      return fetchJoinCode(client.room, singer, fetchImpl);
    },
    singers(names: readonly string[]): void {
      if (names.join("\n") === singers.join("\n")) return;
      singers = [...names];
      recast();
      countMics();
    },
  });
}

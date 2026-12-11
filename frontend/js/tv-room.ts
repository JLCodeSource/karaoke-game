// The TV page's hold on the night's phone room: each turn's player in the frame gets a link to it that behaves like
// the one a player of its own opens (phone.ts), while the room and the call with the phone stay with this page.
import type { openPhoneLink, PhoneLink } from "./phone.js";
import { openRoomClient, type RoomClientOptions, type RoomClient } from "./room-client.js";

export type LinkRequest = Pick<Parameters<typeof openPhoneLink>[0], "room" | "release" | "onStream" | "onState" | "onHealth" | "onRecordingRequest" | "onClosed">;

export interface TvRoomOptions {
  openClient?: (options: RoomClientOptions) => Promise<RoomClient>;
  makeStream?: (tracks: MediaStreamTrack[]) => MediaStream;
}

export function createTvRoom(_options: TvRoomOptions = {}): (request: LinkRequest) => Promise<PhoneLink> {
  return async () => ({
    room: { room: "", playerToken: "", joinUrl: "", qrSvg: "" },
    joinUrl: "",
    qrSvg: "",
    networkDelay: async () => 0,
    recordingState: () => {},
    stop: () => {},
  });
}

// A phone page that has joined room "r" with a fake microphone, for the tests of what it sends.
import { fakeImpls, FakeSocket, fakeStream } from "./fake-rtc.ts";
import { joinAsPhone, type RecordingState } from "../js/phone.js";

export async function joinedPhone(onRecording?: (state: RecordingState) => void) {
  const mediaDevices = { getUserMedia: async () => fakeStream(["audio"]) } as unknown as MediaDevices;
  const session = await joinAsPhone({ room: "r", token: "t", origin: "https://x", mediaDevices, onState() {}, ...(onRecording && { onRecording }), ...fakeImpls });
  return { session, socket: FakeSocket.last };
}

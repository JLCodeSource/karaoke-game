// What a playing page does with a control of the shared list (stub).
import type { ControlMessage } from "./controls.js";

export interface PlayingPage {
  playing(): boolean;
  togglePlay(): void;
  jump(seconds: number): void;
  vocalsOn(): boolean;
  toggleVocals(): void;
  setLevel(channel: "music" | "guide", value: number): void;
  setScene(id: string): boolean;
}

export function applyControl(_page: PlayingPage, _message: ControlMessage): boolean {
  return false;
}

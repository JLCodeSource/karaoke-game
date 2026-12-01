// What the TV does with the singer's video (tv-page.ts draws it; this decides).

export type VideoMode = "box" | "background" | "off";
export type VideoLayout = VideoMode | "hidden";

export interface VideoView {
  play(stream: MediaStream | null): Promise<void>;
  layout(layout: VideoLayout): void;
}

export interface VideoStore {
  read(): string | null;
  write(value: string): void;
}

export interface VideoController {
  show(stream: MediaStream | null): void;
  setMode(mode: VideoMode): void;
  mode(): VideoMode;
  failed(): void;
}

export function parseVideoMode(_value: string | null | undefined): VideoMode | null {
  throw new Error("not implemented");
}

export function nextVideoMode(_mode: VideoMode): VideoMode {
  throw new Error("not implemented");
}

export function createVideoController(_options: { view: VideoView; store: VideoStore; initial: string | null }): VideoController {
  throw new Error("not implemented");
}

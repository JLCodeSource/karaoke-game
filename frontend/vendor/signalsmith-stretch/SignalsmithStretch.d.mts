// Types for the vendored Signalsmith Stretch build (the part the player uses: a pitch shifter as an audio node).

export interface StretchNode extends AudioNode {
  start(): void;
  schedule(options: { semitones?: number; active?: boolean; rate?: number }): void;
  latency(): Promise<number>;
}

export default function SignalsmithStretch(context: BaseAudioContext): Promise<StretchNode>;

// What an AudioWorklet's global scope provides (the DOM library does not declare it).

declare abstract class AudioWorkletProcessor {
  readonly port: MessagePort;
  constructor(options?: { processorOptions?: unknown; numberOfInputs?: number; numberOfOutputs?: number });
  abstract process(inputs: Float32Array[][], outputs: Float32Array[][], parameters: Record<string, Float32Array>): boolean;
}

declare function registerProcessor(name: string, processorCtor: new (options: { processorOptions?: Record<string, number> }) => AudioWorkletProcessor): void;
declare const currentTime: number;
declare const currentFrame: number;
declare const sampleRate: number;

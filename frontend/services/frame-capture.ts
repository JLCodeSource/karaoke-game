// AudioWorklet: collects microphone samples and posts a sliding window every `hop` samples.
// Pitch detection happens on the main thread (js/pitch.js); this file only slices the stream.
// It has no outputs, so the microphone is never played back.

class FrameCapture extends AudioWorkletProcessor {
  private readonly frame: Float32Array;
  private readonly hop: number;
  private filled = 0; // samples written since the window was last posted
  private valid = 0; // samples of real data in the window

  constructor(options: { processorOptions?: Record<string, number> }) {
    super();
    const { frameSize = 2048, hop = 1024 } = options.processorOptions ?? {};
    this.frame = new Float32Array(frameSize);
    this.hop = hop;
  }

  process(inputs: Float32Array[][]): boolean {
    const channel = inputs[0]?.[0];
    if (!channel) return true;
    for (let i = 0; i < channel.length; i++) {
      this.frame.copyWithin(0, 1);
      this.frame[this.frame.length - 1] = channel[i] ?? 0;
      this.valid = Math.min(this.valid + 1, this.frame.length);
      if (++this.filled >= this.hop && this.valid === this.frame.length) {
        this.filled = 0;
        this.port.postMessage({ frame: this.frame.slice(), contextTime: currentTime });
      }
    }
    return true;
  }
}

registerProcessor("frame-capture", FrameCapture);

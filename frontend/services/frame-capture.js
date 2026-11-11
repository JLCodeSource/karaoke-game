// AudioWorklet: collects microphone samples and posts a sliding window every `hop` samples.
// Pitch detection happens on the main thread (js/pitch.js); this file only slices the stream.
// It has no outputs, so the microphone is never played back.

class FrameCapture extends AudioWorkletProcessor {
  constructor(options) {
    super();
    const { frameSize = 2048, hop = 1024 } = options.processorOptions ?? {};
    this.frame = new Float32Array(frameSize);
    this.hop = hop;
    this.filled = 0; // samples written since the window was last posted
    this.valid = 0; // samples of real data in the window
  }

  process(inputs) {
    const channel = inputs[0]?.[0];
    if (!channel) return true;
    for (let i = 0; i < channel.length; i++) {
      this.frame.copyWithin(0, 1);
      this.frame[this.frame.length - 1] = channel[i];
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

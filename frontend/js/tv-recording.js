// Keeping a performance as one video, made on the TV page: the singer's camera, their voice and the backing track, with
// the lyrics and score on top when the singer asked. See tv-recording.test.ts for how the parts come together.
export const FRAME_WIDTH = 960;
export const FRAME_HEIGHT = 540;
export const FRAME_RATE = 24;
export const VIDEO_BITS_PER_SECOND = 1_500_000;
export function createPerformanceRecorder(_parts, _env = {}) {
    return { start: async () => { }, stop: async () => ({ blob: new Blob(), offsetMs: 0 }) };
}

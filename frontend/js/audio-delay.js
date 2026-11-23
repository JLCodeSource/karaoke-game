// Global audio delay: see the tests. (Seam only: behaviour follows.)
export const AUDIO_DELAY_STEP = 0.05;
export const AUDIO_DELAY_LIMIT = 1.5;
export function clampAudioDelay(_seconds) {
    return 0;
}
export function loadAudioDelay(_storage) {
    return 0;
}
export function saveAudioDelay(_seconds, _storage) { }
export function formatAudioDelay(_seconds) {
    return "";
}

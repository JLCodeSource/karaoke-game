export const VOICE_BOOST = 1;
export const VOICE_DEFAULT = 0;
export function connectVoice(context, _source, _destination) {
    return context.createGain();
}
export function loadVoiceLevel(_storage) {
    return 0;
}
export function saveVoiceLevel(_level, _storage) { }

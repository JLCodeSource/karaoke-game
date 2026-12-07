"""Names and limits every service agrees on: Redpanda topics, MinIO buckets and the audio length cap.

Services read overrides from the environment where they always did (for example ``VOCAL_BUCKET``); these are
the defaults, kept in one place so a rename is a one-line change.
"""

import os

# Redpanda topics
AUDIO_COMMANDS_TOPIC = "audio-commands"  # split / extract_melody requests
SEPARATED_EVENTS_TOPIC = "separated-events"  # separator progress
MELODY_EVENTS_TOPIC = "melody-events"  # note extraction progress
LYRICS_EVENTS_TOPIC = "lyrics-events"  # lyrics stored by the ingest endpoint

# MinIO buckets
SOURCE_BUCKET = "karaoke-source"  # uploaded audio and the song manifest
LYRICS_BUCKET = "karaoke-lyrics"
VOCALS_BUCKET = "karaoke-vocals"
ACCOMPANIMENT_BUCKET = "karaoke-accompaniment"
MELODY_BUCKET = "karaoke-melody"
RECORDINGS_BUCKET = "karaoke-recordings"  # singers' takes; private: only the API reads it, as the owner
PITCH_TRACES_BUCKET = "karaoke-pitch-traces"  # pitch debug traces; private: only the API reads it, for the coordinator

# Longest audio the game takes, in seconds: the API refuses an upload whose header declares more, and the separator
# refuses a file that decodes to more. One value for both, so they cannot disagree (env MAX_AUDIO_SECONDS).
DEFAULT_MAX_AUDIO_SECONDS = 30 * 60


def max_audio_seconds() -> int:
    """The audio length cap in seconds, read from MAX_AUDIO_SECONDS on each call so tests can change it."""
    return int(os.getenv("MAX_AUDIO_SECONDS", str(DEFAULT_MAX_AUDIO_SECONDS)))


# Versions of the processing that makes each song's derived files. Bump one when its model or method changes:
# songs made by an older version can then be found and processed again from their stored original.
SEPARATION_VERSION = "1"
MELODY_VERSION = "1"

# Object keys, as {song_id}{suffix}
VOCALS_SUFFIX = "_vocals.mp3"
ACCOMPANIMENT_SUFFIX = "_accompaniment.mp3"

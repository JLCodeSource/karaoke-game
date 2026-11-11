"""Names every service agrees on: Redpanda topics and MinIO buckets.

Services read overrides from the environment where they always did (for example ``VOCAL_BUCKET``); these are
the defaults, kept in one place so a rename is a one-line change.
"""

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

# Object keys, as {song_id}{suffix}
VOCALS_SUFFIX = "_vocals.mp3"
ACCOMPANIMENT_SUFFIX = "_accompaniment.mp3"

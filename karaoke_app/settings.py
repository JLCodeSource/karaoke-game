"""Runtime configuration for karaoke_app, read from the environment on each call so tests can change it."""

import os
from dataclasses import dataclass

from shared import config

DEFAULT_MAX_UPLOAD_MB = 100
DEFAULT_PITCH_TRACE_MAX_BYTES = 2 * 1024 * 1024  # two minutes of 100 frames a second is about 1 MB
DEFAULT_MAX_COUNT = 200  # pitch traces kept; saving another drops the oldest
DEFAULT_MAX_AGE_DAYS = 7.0  # pitch traces older than this are dropped
DEFAULT_TRUSTED_PROXIES = "172.16.0.0/12"  # Docker's bridge networks, where Caddy reaches the app; not a home LAN's 192.168


@dataclass(frozen=True)
class Settings:
    source_bucket: str
    lyrics_bucket: str
    vocals_bucket: str
    accompaniment_bucket: str
    melody_bucket: str
    recordings_bucket: str
    pitch_traces_bucket: str
    audio_commands_topic: str
    lyrics_events_topic: str
    api_key: str | None
    max_upload_bytes: int
    pitch_trace_max_bytes: int  # the largest pitch debug trace the API accepts
    pitch_trace_max_count: int  # how many pitch traces are kept (the oldest go first)
    pitch_trace_max_age_days: float  # how long a pitch trace is kept
    cors_origins: list[str]
    database_url: str | None
    music_root: str | None  # the music folder as the app sees it (docker-compose mounts MUSIC_DIR there)
    karaoke_host: str | None  # the name or LAN address phones use (KARAOKE_HOST); None or loopback: find it
    https: bool  # the Caddy https profile is on (KARAOKE_HTTPS): phone links are https on https_port
    https_port: int
    trusted_proxies: list[str]  # addresses or networks whose X-Forwarded-For uvicorn believes (TRUSTED_PROXIES)
    api_docs: bool  # serve /docs, /redoc and /openapi.json (API_DOCS=1; development only, off by default)
    rate_limit_window_seconds: float  # stub
    rate_limit_queue: int  # stub
    rate_limit_guest_scores: int  # stub
    rate_limit_phone_rooms: int  # stub
    enrich_online: bool  # look up missing lyrics and cover art on LRCLIB / MusicBrainz (ENRICH_ONLINE=0 to stop)


def get_settings() -> Settings:
    return Settings(
        source_bucket=os.getenv("MINIO_SOURCE_BUCKET", config.SOURCE_BUCKET),
        lyrics_bucket=os.getenv("MINIO_LYRICS_BUCKET", config.LYRICS_BUCKET),
        vocals_bucket=os.getenv("MINIO_VOCALS_BUCKET", config.VOCALS_BUCKET),
        accompaniment_bucket=os.getenv("MINIO_ACCOMPANIMENT_BUCKET", config.ACCOMPANIMENT_BUCKET),
        melody_bucket=os.getenv("MINIO_MELODY_BUCKET", config.MELODY_BUCKET),
        recordings_bucket=os.getenv("MINIO_RECORDINGS_BUCKET", config.RECORDINGS_BUCKET),
        pitch_traces_bucket=os.getenv("MINIO_PITCH_TRACES_BUCKET", config.PITCH_TRACES_BUCKET),
        audio_commands_topic=os.getenv("AUDIO_COMMAND_TOPIC", config.AUDIO_COMMANDS_TOPIC),
        lyrics_events_topic=os.getenv("LYRICS_EVENT_TOPIC", config.LYRICS_EVENTS_TOPIC),
        api_key=os.getenv("KARAOKE_API_KEY") or None,
        max_upload_bytes=int(float(os.getenv("MAX_UPLOAD_MB", str(DEFAULT_MAX_UPLOAD_MB))) * 1024 * 1024),
        pitch_trace_max_bytes=int(os.getenv("PITCH_TRACE_MAX_BYTES", str(DEFAULT_PITCH_TRACE_MAX_BYTES))),
        pitch_trace_max_count=int(os.getenv("PITCH_TRACE_MAX_COUNT", str(DEFAULT_MAX_COUNT))),
        pitch_trace_max_age_days=float(os.getenv("PITCH_TRACE_MAX_AGE_DAYS", str(DEFAULT_MAX_AGE_DAYS))),
        database_url=os.getenv("DATABASE_URL") or None,
        music_root=os.getenv("MUSIC_ROOT") or None,
        trusted_proxies=[p.strip() for p in os.getenv("TRUSTED_PROXIES", DEFAULT_TRUSTED_PROXIES).split(",") if p.strip()],
        api_docs=os.getenv("API_DOCS", "").strip().casefold() in ("1", "true", "yes", "on"),
        rate_limit_window_seconds=0.0,
        rate_limit_queue=0,
        rate_limit_guest_scores=0,
        rate_limit_phone_rooms=0,
        enrich_online=os.getenv("ENRICH_ONLINE", "1") != "0",
        karaoke_host=os.getenv("KARAOKE_HOST", "").strip() or None,
        https=os.getenv("KARAOKE_HTTPS", "") not in ("", "0"),
        https_port=int(os.getenv("HTTPS_PORT", "8443")),
        cors_origins=[
            o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:8000,http://127.0.0.1:8000").split(",") if o.strip()
        ],
    )

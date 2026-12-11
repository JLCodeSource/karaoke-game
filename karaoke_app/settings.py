"""Runtime configuration for karaoke_app, read from the environment on each call so tests can change it."""

import os
from dataclasses import dataclass

from shared import config
from shared.separation_options import get_option

DEFAULT_IMPORT_SEPARATION_OPTIONS = "fast,melband,high,bsr368"
DEFAULT_MAX_UPLOAD_MB = 100
DEFAULT_FIND_MISSING_BATCH = 50  # lookups between pauses, when a run has more than 100
DEFAULT_FIND_MISSING_PAUSE_SECONDS = 60.0
DEFAULT_PITCH_TRACE_MAX_BYTES = 2 * 1024 * 1024  # two minutes of 100 frames a second is about 1 MB
DEFAULT_MAX_COUNT = 200  # pitch traces kept; saving another drops the oldest
DEFAULT_MAX_AGE_DAYS = 7.0  # pitch traces older than this are dropped
DEFAULT_HOST_AUDIT_KEEP_DAYS = 180.0  # route changes in the host audit log are kept this long (0 = forever)
DEFAULT_HOST_AUDIT_KEEP_GRANTS_DAYS = 720.0  # grant and revoke rows are kept longer (0 = forever)
DEFAULT_MAX_MANIFEST_BYTES = 64 * 1024  # a song upload's manifest
DEFAULT_MAX_LYRICS_BYTES = 1024 * 1024  # a song upload's lyrics
DEFAULT_MAX_SIDECAR_BYTES = 1024 * 1024  # a .lrc file beside a song
DEFAULT_MAX_COVER_BYTES = 10 * 1024 * 1024  # a cover or folder image
DEFAULT_TRUSTED_PROXIES = "172.16.0.0/12"  # Docker's bridge networks, where Caddy reaches the app; not a home LAN's 192.168
# The open write routes (no login at a party) are limited per client address. Each address is one phone or laptop, so
# these allow a busy party but stop a flood.
DEFAULT_RATE_LIMIT_WINDOW_SECONDS = 60.0
DEFAULT_RATE_LIMIT_QUEUE = 120  # a few changes a second from one screen
DEFAULT_RATE_LIMIT_GUEST_SCORES = 30  # a song takes minutes; this is generous
DEFAULT_RATE_LIMIT_PHONE_ROOMS = 60  # one room per phone pairing; the browser tests open many
DEFAULT_RATE_LIMIT_SIGN_UP = 10  # accounts per address per window: a table of friends signing up, not a bot
DEFAULT_RATE_LIMIT_SHARED_VIEWS = 300  # share-link views and plays: a video plays as many Range requests
DEFAULT_RATE_LIMIT_EXPORTS = 20  # UltraStar zips a host may download: each one reads a song's audio out of storage
# Phone rooms and their WebSocket (docs/security/phone-rooms.md). A room joins the TV's player page and a guest's phone.
DEFAULT_PHONE_ROOM_HOURS = 6  # a room ends this long after it opened, even while connected
DEFAULT_PHONE_IDLE_MINUTES = 30  # ... or this long after the last connection left
DEFAULT_PHONE_MAX_ROOMS = 200  # live rooms in all; the stalest goes first (connected rooms last)
DEFAULT_PHONE_MAX_ROOMS_PER_ADDRESS = 20  # live rooms one address holds; its own stalest goes first
DEFAULT_PHONE_MAX_FRAME_BYTES = 256 * 1024  # a larger frame closes the connection
DEFAULT_PHONE_MAX_MESSAGES_PER_SECOND = 100  # per connection
DEFAULT_PHONE_MAX_BYTES_PER_SECOND = 1024 * 1024  # per connection
DEFAULT_PHONE_JOIN_ATTEMPTS_PER_WINDOW = 60  # WebSocket joins (right or wrong) per address per rate-limit window
DEFAULT_PHONE_MAX_SEATS = 1  # phones in one room at once; the player pages take one until they use room-client.ts
DEFAULT_PHONE_SEAT_GRACE_SECONDS = 60.0  # how long a phone that left keeps its seat from other phones


def _int_env(name: str, default: int) -> int:
    return int(os.getenv(name, str(default)))


def _float_env(name: str, default: float) -> float:
    return float(os.getenv(name, str(default)))


def music_forced_read_only() -> bool:
    """MUSIC_READ_ONLY says the music folder is mounted read-only (anything but unset or "false")."""
    return os.getenv("MUSIC_READ_ONLY", "").strip().lower() not in ("", "false")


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
    sign_up_approval: bool  # SIGN_UP=approval: a new account waits for an administrator (default: open)
    host_audit_keep_days: float  # HOST_AUDIT_KEEP_DAYS
    host_audit_keep_grants_days: float  # HOST_AUDIT_KEEP_GRANTS_DAYS
    database_url: str | None
    music_root: str | None  # the music folder as the app sees it (docker-compose mounts the host music folder there)
    karaoke_host: str | None  # the name or LAN address phones use (KARAOKE_HOST); None or loopback: find it
    https: bool  # the Caddy https profile is on (KARAOKE_HTTPS): phone links are https on https_port
    https_port: int
    trusted_proxies: list[str]  # addresses or networks whose X-Forwarded-For uvicorn believes (TRUSTED_PROXIES)
    api_docs: bool  # serve /docs, /redoc and /openapi.json (API_DOCS=1; development only, off by default)
    rate_limit_window_seconds: float  # the span the open-route limits below count over (RATE_LIMIT_WINDOW_SECONDS)
    rate_limit_queue: int  # queue changes one address may make per window (RATE_LIMIT_QUEUE)
    rate_limit_guest_scores: int  # guest scores one address may post per window (RATE_LIMIT_GUEST_SCORES)
    rate_limit_phone_rooms: int  # phone rooms one address may open per window (RATE_LIMIT_PHONE_ROOMS)
    rate_limit_sign_up: int  # accounts one address may create per window (RATE_LIMIT_SIGN_UP)
    rate_limit_shared_views: int  # share-link views and plays one address may make per window (RATE_LIMIT_SHARED_VIEWS)
    rate_limit_exports: int  # UltraStar zips one address may download per window (RATE_LIMIT_EXPORTS)
    phone_room_hours: float  # PHONE_ROOM_HOURS
    phone_idle_minutes: float  # PHONE_IDLE_MINUTES
    phone_max_rooms: int  # PHONE_MAX_ROOMS
    phone_max_rooms_per_address: int  # PHONE_MAX_ROOMS_PER_ADDRESS
    phone_max_frame_bytes: int  # PHONE_MAX_FRAME_BYTES
    phone_max_messages_per_second: int  # PHONE_MAX_MESSAGES_PER_SECOND
    phone_max_bytes_per_second: int  # PHONE_MAX_BYTES_PER_SECOND
    phone_join_attempts_per_window: int  # PHONE_JOIN_ATTEMPTS_PER_WINDOW
    phone_max_seats: int  # PHONE_MAX_SEATS
    phone_seat_grace_seconds: float  # PHONE_SEAT_GRACE_SECONDS
    max_manifest_bytes: int
    max_lyrics_bytes: int
    max_audio_seconds: int
    max_sidecar_bytes: int
    max_cover_bytes: int
    enrich_online: bool  # look up missing lyrics and cover art on LRCLIB / MusicBrainz (ENRICH_ONLINE=0 to stop)
    find_missing_batch: int = DEFAULT_FIND_MISSING_BATCH  # FIND_MISSING_BATCH
    find_missing_pause_seconds: float = DEFAULT_FIND_MISSING_PAUSE_SECONDS  # FIND_MISSING_PAUSE_SECONDS
    # the separation options an import runs, fastest first: the first makes the song playable, the rest run later
    import_separation_options: tuple[str, ...] = ()
    music_writable: bool = True  # mounted read-write (not MUSIC_READ_ONLY=true); renaming also needs the Admin switch

    @property
    def first_import_option(self) -> str:
        """The option an import separates with first, the fastest: it makes the song playable."""
        return self.import_separation_options[0]

    @property
    def later_import_options(self) -> tuple[str, ...]:
        """The options an import runs after its first, fastest first, when no first run is waiting."""
        return self.import_separation_options[1:]


def _fastest_first(names: str) -> tuple[str, ...]:
    """The comma-separated option names, fastest first by their benchmarked rate (an unknown name is a ValueError)."""
    options = [get_option(name.strip()) for name in names.split(",") if name.strip()]
    if not options:
        msg = "IMPORT_SEPARATION_OPTIONS names no separation option"
        raise ValueError(msg)
    unmeasured = float("inf")  # an option without a measured rate goes after the measured ones
    ordered = sorted(options, key=lambda option: option.expected_seconds_per_audio_minute or unmeasured)
    return tuple(dict.fromkeys(option.name for option in ordered))


def _sign_up_approval() -> bool:
    """Whether SIGN_UP is "approval"; anything but that or "open" is a ValueError, not a silently open door."""
    value = os.getenv("SIGN_UP", "").strip().casefold() or "open"
    if value not in ("open", "approval"):
        msg = f'SIGN_UP must be "open" or "approval", not {value!r}'
        raise ValueError(msg)
    return value == "approval"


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
        max_upload_bytes=int(_float_env("MAX_UPLOAD_MB", DEFAULT_MAX_UPLOAD_MB) * 1024 * 1024),
        pitch_trace_max_bytes=_int_env("PITCH_TRACE_MAX_BYTES", DEFAULT_PITCH_TRACE_MAX_BYTES),
        pitch_trace_max_count=_int_env("PITCH_TRACE_MAX_COUNT", DEFAULT_MAX_COUNT),
        pitch_trace_max_age_days=_float_env("PITCH_TRACE_MAX_AGE_DAYS", DEFAULT_MAX_AGE_DAYS),
        sign_up_approval=_sign_up_approval(),
        host_audit_keep_days=_float_env("HOST_AUDIT_KEEP_DAYS", DEFAULT_HOST_AUDIT_KEEP_DAYS),
        host_audit_keep_grants_days=_float_env("HOST_AUDIT_KEEP_GRANTS_DAYS", DEFAULT_HOST_AUDIT_KEEP_GRANTS_DAYS),
        database_url=os.getenv("DATABASE_URL") or None,
        music_root=os.getenv("MUSIC_ROOT") or None,
        trusted_proxies=[p.strip() for p in os.getenv("TRUSTED_PROXIES", DEFAULT_TRUSTED_PROXIES).split(",") if p.strip()],
        api_docs=os.getenv("API_DOCS", "").strip().casefold() in ("1", "true", "yes", "on"),
        rate_limit_window_seconds=_float_env("RATE_LIMIT_WINDOW_SECONDS", DEFAULT_RATE_LIMIT_WINDOW_SECONDS),
        rate_limit_queue=_int_env("RATE_LIMIT_QUEUE", DEFAULT_RATE_LIMIT_QUEUE),
        rate_limit_guest_scores=_int_env("RATE_LIMIT_GUEST_SCORES", DEFAULT_RATE_LIMIT_GUEST_SCORES),
        rate_limit_phone_rooms=_int_env("RATE_LIMIT_PHONE_ROOMS", DEFAULT_RATE_LIMIT_PHONE_ROOMS),
        rate_limit_sign_up=_int_env("RATE_LIMIT_SIGN_UP", DEFAULT_RATE_LIMIT_SIGN_UP),
        rate_limit_shared_views=_int_env("RATE_LIMIT_SHARED_VIEWS", DEFAULT_RATE_LIMIT_SHARED_VIEWS),
        rate_limit_exports=_int_env("RATE_LIMIT_EXPORTS", DEFAULT_RATE_LIMIT_EXPORTS),
        phone_room_hours=_float_env("PHONE_ROOM_HOURS", DEFAULT_PHONE_ROOM_HOURS),
        phone_idle_minutes=_float_env("PHONE_IDLE_MINUTES", DEFAULT_PHONE_IDLE_MINUTES),
        phone_max_rooms=_int_env("PHONE_MAX_ROOMS", DEFAULT_PHONE_MAX_ROOMS),
        phone_max_rooms_per_address=_int_env("PHONE_MAX_ROOMS_PER_ADDRESS", DEFAULT_PHONE_MAX_ROOMS_PER_ADDRESS),
        phone_max_frame_bytes=_int_env("PHONE_MAX_FRAME_BYTES", DEFAULT_PHONE_MAX_FRAME_BYTES),
        phone_max_messages_per_second=_int_env("PHONE_MAX_MESSAGES_PER_SECOND", DEFAULT_PHONE_MAX_MESSAGES_PER_SECOND),
        phone_max_bytes_per_second=_int_env("PHONE_MAX_BYTES_PER_SECOND", DEFAULT_PHONE_MAX_BYTES_PER_SECOND),
        phone_join_attempts_per_window=_int_env("PHONE_JOIN_ATTEMPTS_PER_WINDOW", DEFAULT_PHONE_JOIN_ATTEMPTS_PER_WINDOW),
        phone_max_seats=_int_env("PHONE_MAX_SEATS", DEFAULT_PHONE_MAX_SEATS),
        phone_seat_grace_seconds=_float_env("PHONE_SEAT_GRACE_SECONDS", DEFAULT_PHONE_SEAT_GRACE_SECONDS),
        max_manifest_bytes=_int_env("MAX_MANIFEST_BYTES", DEFAULT_MAX_MANIFEST_BYTES),
        max_lyrics_bytes=_int_env("MAX_LYRICS_BYTES", DEFAULT_MAX_LYRICS_BYTES),
        max_audio_seconds=config.max_audio_seconds(),
        max_sidecar_bytes=_int_env("MAX_SIDECAR_BYTES", DEFAULT_MAX_SIDECAR_BYTES),
        max_cover_bytes=_int_env("MAX_COVER_BYTES", DEFAULT_MAX_COVER_BYTES),
        find_missing_batch=max(1, _int_env("FIND_MISSING_BATCH", DEFAULT_FIND_MISSING_BATCH)),
        find_missing_pause_seconds=_float_env("FIND_MISSING_PAUSE_SECONDS", DEFAULT_FIND_MISSING_PAUSE_SECONDS),
        enrich_online=os.getenv("ENRICH_ONLINE", "1") != "0",
        import_separation_options=_fastest_first(os.getenv("IMPORT_SEPARATION_OPTIONS", DEFAULT_IMPORT_SEPARATION_OPTIONS)),
        music_writable=not music_forced_read_only(),
        karaoke_host=os.getenv("KARAOKE_HOST", "").strip() or None,
        https=os.getenv("KARAOKE_HTTPS", "") not in ("", "0"),
        https_port=_int_env("HTTPS_PORT", 8443),
        cors_origins=[
            o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:8000,http://127.0.0.1:8000").split(",") if o.strip()
        ],
    )

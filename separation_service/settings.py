"""Runtime configuration for separation_service, read from the environment on each call so tests can change it."""

import os
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass

from shared.config import (
    ACCOMPANIMENT_BUCKET,
    AUDIO_COMMANDS_TOPIC,
    SEPARATED_EVENTS_TOPIC,
    SOURCE_BUCKET,
    VOCALS_BUCKET,
)
from shared.separation_options import get_option

# The options (fast, high, melband, bsr368) live in shared/separation_options.py, with each one's model file, overlap
# and precision. "high" (the default) is a BS-RoFormer (610 MB) and "fast" a small 2-stem MDX-Net model (64 MB) for
# CPU-only or low-memory hosts. SEPARATION_MODEL / SEPARATION_MODEL_HIGH swap the model file of "fast" / "high".
DEFAULT_MODEL = get_option("fast").model
DEFAULT_MODEL_HIGH = get_option("high").model
DEFAULT_MODEL_DIR = os.path.join(tempfile.gettempdir(), "audio-separator-models")

# SEPARATION_OVERLAP and SEPARATION_HALF_PRECISION (auto, true, false) override every option's own overlap and precision
# (see shared/separation_options.py for what they mean).
DEFAULT_OVERLAP = 2
DEFAULT_HALF_PRECISION = "auto"

DEFAULT_HOST = "127.0.0.1"  # the image runs uvicorn itself and binds 0.0.0.0
DEFAULT_PORT = 5000
DEFAULT_MAX_CONCURRENT = 5


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    model: str
    model_high: str
    model_dir: str
    overlap: int  # passes per chunk for the RoFormer model, at least 1
    half_precision: str  # "auto" (on when CUDA is available) or a boolean word; see separator_options
    force_cpu: bool
    vocal_bucket: str
    accompaniment_bucket: str
    source_bucket: str
    event_topic: str
    command_topic: str
    max_concurrent: int


def _overlap(raw: str) -> int:
    try:
        return max(1, int(raw))
    except ValueError:
        return DEFAULT_OVERLAP


def get_settings(env: Mapping[str, str] | None = None) -> Settings:
    """The settings from ``env`` (default: the process environment)."""
    env = os.environ if env is None else env
    return Settings(
        host=env.get("HOST", DEFAULT_HOST),
        port=int(env.get("PORT", str(DEFAULT_PORT))),
        model=env.get("SEPARATION_MODEL", DEFAULT_MODEL),
        model_high=env.get("SEPARATION_MODEL_HIGH", DEFAULT_MODEL_HIGH),
        model_dir=env.get("AUDIO_SEPARATOR_MODEL_DIR", DEFAULT_MODEL_DIR),
        overlap=_overlap(env.get("SEPARATION_OVERLAP", str(DEFAULT_OVERLAP))),
        half_precision=env.get("SEPARATION_HALF_PRECISION", DEFAULT_HALF_PRECISION).strip().lower(),
        force_cpu=env.get("FORCE_CPU_MODE", "false").lower() == "true",
        vocal_bucket=env.get("VOCAL_BUCKET", VOCALS_BUCKET),
        accompaniment_bucket=env.get("ACCOMPANIMENT_BUCKET", ACCOMPANIMENT_BUCKET),
        source_bucket=env.get("SOURCE_BUCKET", SOURCE_BUCKET),
        event_topic=env.get("SEPARATED_EVENT_TOPIC", SEPARATED_EVENTS_TOPIC),
        command_topic=env.get("AUDIO_COMMAND_TOPIC", AUDIO_COMMANDS_TOPIC),
        max_concurrent=int(env.get("MAX_CONCURRENT_SEPARATIONS", str(DEFAULT_MAX_CONCURRENT))),
    )

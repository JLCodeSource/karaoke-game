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

# Two quality tiers. "high" (the default) is a BS-RoFormer (610 MB): in a blind listening test its vocals were
# clearly cleaner on 3 of 4 songs (the 4th tied), and the vocal stem is what the note mapping is built from.
# On the 4 GB RTX A1000 it runs at about 0.5x real time. "fast" is a small 2-stem MDX-Net model (64 MB) for
# CPU-only or low-memory hosts (a command with params {"quality": "fast"}). Override either with
# SEPARATION_MODEL / SEPARATION_MODEL_HIGH (any filename listed by `audio-separator --list_models`).
DEFAULT_MODEL = "UVR-MDX-NET-Inst_HQ_3.onnx"
DEFAULT_MODEL_HIGH = "model_bs_roformer_ep_317_sdr_12.9755.ckpt"
# More choices while the project is an MVP (the 23 Nov listen test: 4 songs, blind, 1-5 for vocals / backing):
# "melband" (Kim Mel-Band RoFormer, 4.25 / 4.0, the fastest of the good ones) and "bsr368" (another BS-RoFormer,
# 4.0 / 4.0). "high" (4.0 / 4.0) stays the default; "fast" scored 2.75 / 2.5 because it is an instrumental model
# whose vocals are the residual, but it stays as the lightest option.
EXTRA_QUALITY_MODELS = {
    "melband": "vocals_mel_band_roformer.ckpt",
    "bsr368": "model_bs_roformer_ep_368_sdr_12.9628.ckpt",
}
DEFAULT_MODEL_DIR = os.path.join(tempfile.gettempdir(), "audio-separator-models")

# How hard the "high" (RoFormer) model works. audio-separator's own default overlap is 8: every chunk is run 8 times
# over, which on the RTX A1000 took 755 s per minute of audio (and about two hours for a song on the CPU). Overlap 2
# with half precision took 163 s, 4.6x faster. Overlap is the number of passes per chunk (more is a little smoother);
# half precision only applies on a GPU. SEPARATION_OVERLAP and SEPARATION_HALF_PRECISION (auto, true, false) change them.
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

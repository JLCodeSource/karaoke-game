"""
Audio separation engine for the Karaoke System.

Splits a song into vocals and accompaniment with audio-separator (PyTorch / ONNX),
which replaces Spleeter and its TensorFlow 2.12 / Python < 3.12 pins.
"""

import contextlib
import os
import tempfile
import threading
from pathlib import Path
from typing import TypedDict

import numpy as np
import onnxruntime
import soundfile
from audio_separator.separator import Separator

from shared.utils.logger import logger

# Two quality tiers. "high" (the default) is a BS-RoFormer (610 MB): in a blind listening test its vocals were
# clearly cleaner on 3 of 4 songs (the 4th tied), and the vocal stem is what the note mapping is built from.
# On the 4 GB RTX A1000 it runs at about 0.5x real time. "fast" is a small 2-stem MDX-Net model (64 MB) for
# CPU-only or low-memory hosts (a command with params {"quality": "fast"}). Override either with
# SEPARATION_MODEL / SEPARATION_MODEL_HIGH (any filename listed by `audio-separator --list_models`).
QUALITY_FAST = "fast"
QUALITY_HIGH = "high"
DEFAULT_MODEL = "UVR-MDX-NET-Inst_HQ_3.onnx"
DEFAULT_MODEL_HIGH = "model_bs_roformer_ep_317_sdr_12.9755.ckpt"
MIN_SECONDS = 1.0  # the RoFormer STFT fails on inputs shorter than its window, so shorter clips are padded with silence
DEFAULT_MODEL_DIR = os.path.join(tempfile.gettempdir(), "audio-separator-models")
OUTPUT_FORMAT = "MP3"

# How hard the "high" (RoFormer) model works. audio-separator's own default overlap is 8: every chunk is run 8 times
# over, which on the RTX A1000 took 755 s per minute of audio (and about two hours for a song on the CPU). Overlap 2
# with half precision took 163 s, 4.6x faster. Overlap is the number of passes per chunk (more is a little smoother);
# half precision only applies on a GPU. SEPARATION_OVERLAP and SEPARATION_HALF_PRECISION (auto, true, false) change them.
DEFAULT_OVERLAP = 2

VOCALS_NAME = "vocals"
ACCOMPANIMENT_NAME = "accompaniment"


class SeparationError(Exception):
    """Raised when audio cannot be separated."""


def preload_onnx_cuda_libraries() -> bool:
    """
    Make the pip-installed CUDA/cuDNN libraries visible to ONNX Runtime before an ONNX model is loaded.

    Without this the CUDA provider fails with e.g. "Failed to load libcurand.so.10" and ONNX Runtime silently
    falls back to the CPU. Does nothing (and never raises) on a CPU-only install.

    Returns:
        True if the preload ran.
    """
    try:
        if "CUDAExecutionProvider" not in onnxruntime.get_available_providers() or not hasattr(onnxruntime, "preload_dlls"):
            return False
        onnxruntime.preload_dlls()
    except (OSError, RuntimeError) as err:  # a failed preload only costs speed, never the separation
        logger.warning("Could not preload ONNX Runtime CUDA libraries, the CPU may be used: %s", err)
        return False
    return True


class MdxcParams(TypedDict):
    segment_size: int
    override_model_segment_size: bool
    batch_size: int
    overlap: int
    pitch_shift: int


class SeparatorOptions(TypedDict):
    use_autocast: bool
    mdxc_params: MdxcParams


def separator_options(env: dict[str, str] | None = None, *, cuda: bool | None = None) -> SeparatorOptions:
    """Keyword arguments for audio-separator's Separator: overlap and half precision for the RoFormer model."""
    env = dict(os.environ) if env is None else env
    try:
        overlap = max(1, int(env.get("SEPARATION_OVERLAP", DEFAULT_OVERLAP)))
    except ValueError:
        overlap = DEFAULT_OVERLAP
    half = env.get("SEPARATION_HALF_PRECISION", "auto").strip().lower()
    if half == "auto":
        if cuda is None:
            import torch

            cuda = bool(torch.cuda.is_available())
        use_autocast = cuda
    else:
        use_autocast = half in {"1", "true", "yes", "on"}
    return {
        "use_autocast": use_autocast,
        "mdxc_params": {
            "segment_size": 256,
            "override_model_segment_size": False,
            "batch_size": 1,
            "overlap": overlap,
            "pitch_shift": 0,
        },
    }


class SeparationEngine:
    """Lazily loads one audio-separator model and separates files into vocals and accompaniment."""

    def __init__(
        self, model_filename: str | None = None, model_dir: str | None = None, high_model_filename: str | None = None
    ) -> None:
        self.model_filename: str = model_filename or os.environ.get("SEPARATION_MODEL", DEFAULT_MODEL)
        self.high_model_filename: str = high_model_filename or os.environ.get("SEPARATION_MODEL_HIGH", DEFAULT_MODEL_HIGH)
        self._loaded_filename: str | None = None
        self.model_dir = model_dir or os.getenv("AUDIO_SEPARATOR_MODEL_DIR", DEFAULT_MODEL_DIR)
        self._separator: Separator | None = None
        # The loaded model and its output directory are shared state, so serialise separations.
        self._lock = threading.Lock()

    @property
    def loaded_model(self) -> str | None:
        """The model file loaded now, or None before the first separation."""
        return self._loaded_filename

    def _model_for(self, quality: str) -> str:
        if quality == QUALITY_FAST:
            return self.model_filename
        if quality == QUALITY_HIGH:
            return self.high_model_filename
        msg = f"Unknown separation quality: {quality!r} (use '{QUALITY_FAST}' or '{QUALITY_HIGH}')"
        raise ValueError(msg)

    def _load(self, output_dir: str, model_filename: str) -> Separator:
        # Only one model is kept in memory; switching quality reloads (the 4 GB GPU can't hold both).
        if self._separator is None or self._loaded_filename != model_filename:
            logger.info("Loading separation model %s (models cached in %s)", model_filename, self.model_dir)
            if model_filename.endswith(".onnx"):
                preload_onnx_cuda_libraries()
            self._separator = Separator(
                output_dir=output_dir,
                output_format=OUTPUT_FORMAT,
                model_file_dir=self.model_dir,
                **separator_options(),
            )
            self._separator.load_model(model_filename=model_filename)
            self._loaded_filename = model_filename
        # The loaded model keeps its own copy of the output directory (set when the model was loaded),
        # so point both at this call's directory.
        self._separator.output_dir = output_dir
        if self._separator.model_instance is not None:
            self._separator.model_instance.output_dir = output_dir
        return self._separator

    @staticmethod
    def _padded_if_short(audio_path: str, pad_dir: str) -> str:
        """Return ``audio_path``, or a silence-padded copy in ``pad_dir`` if it is non-empty but shorter than MIN_SECONDS."""
        with contextlib.suppress(soundfile.LibsndfileError, RuntimeError):
            info = soundfile.info(audio_path)
            minimum = int(MIN_SECONDS * info.samplerate)
            if 0 < info.frames < minimum:  # empty audio is left alone so it still fails loudly
                data, rate = soundfile.read(audio_path, always_2d=True)
                padded = Path(pad_dir) / "padded.wav"
                soundfile.write(padded, np.pad(data, ((0, minimum - len(data)), (0, 0))), rate)
                return str(padded)
        return audio_path

    def separate(self, audio_path: str, output_dir: str, quality: str = QUALITY_HIGH) -> tuple[str, str]:
        """
        Separate ``audio_path`` and write ``vocals.mp3`` and ``accompaniment.mp3`` into ``output_dir``.

        Returns:
            (vocals_path, accompaniment_path)

        Raises:
            FileNotFoundError: If the input file does not exist.
            ValueError: If ``quality`` is not a known tier.
            SeparationError: For any separation failure.
        """
        if not os.path.exists(audio_path):
            msg = f"Audio file not found: {audio_path}"
            raise FileNotFoundError(msg)

        model_filename = self._model_for(quality)
        os.makedirs(output_dir, exist_ok=True)
        try:
            with tempfile.TemporaryDirectory() as pad_dir, self._lock:
                separator = self._load(output_dir, model_filename)
                separator.separate(
                    self._padded_if_short(audio_path, pad_dir),
                    custom_output_names={"Vocals": VOCALS_NAME, "Instrumental": ACCOMPANIMENT_NAME},
                )
        except Exception as err:
            logger.exception("Separation failed for %s", audio_path)
            msg = f"Failed to separate audio: {err}"
            raise SeparationError(msg) from err

        extension = OUTPUT_FORMAT.lower()
        vocals = Path(output_dir) / f"{VOCALS_NAME}.{extension}"
        accompaniment = Path(output_dir) / f"{ACCOMPANIMENT_NAME}.{extension}"
        for expected in (vocals, accompaniment):
            if not expected.exists():
                msg = f"Expected output not found after separation: {expected}"
                raise SeparationError(msg)
        return str(vocals), str(accompaniment)

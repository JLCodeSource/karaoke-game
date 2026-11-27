"""
Audio separation engine for the Karaoke System.

Splits a song into vocals and accompaniment with audio-separator (PyTorch / ONNX),
which replaces Spleeter and its TensorFlow 2.12 / Python < 3.12 pins.
"""

import contextlib
import os
import tempfile
import threading
from dataclasses import replace
from pathlib import Path
from typing import TypedDict

import numpy as np
import onnxruntime
import soundfile
from audio_separator.separator import Separator

from settings import get_settings
from shared.separation_options import DEFAULT_OPTION, SeparationOption, get_option
from shared.utils.logger import logger

QUALITY_FAST = "fast"
QUALITY_HIGH = "high"
MIN_SECONDS = 1.0  # the RoFormer STFT fails on inputs shorter than its window, so shorter clips are padded with silence
OUTPUT_FORMAT = "MP3"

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


def separator_options(
    env: dict[str, str] | None = None, *, cuda: bool | None = None, option: SeparationOption | None = None
) -> SeparatorOptions:
    """
    Keyword arguments for audio-separator's Separator: overlap and half precision for the RoFormer model.

    They come from the registry ``option`` (default: the default option), unless SEPARATION_OVERLAP or
    SEPARATION_HALF_PRECISION is set, which overrides every option.
    """
    option = option or get_option(DEFAULT_OPTION)
    environment = os.environ if env is None else env
    settings = get_settings(env)
    overlap = settings.overlap if "SEPARATION_OVERLAP" in environment else option.overlap
    half = settings.half_precision if "SEPARATION_HALF_PRECISION" in environment else option.half_precision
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
        self.model_filename: str = model_filename or get_settings().model
        self.high_model_filename: str = high_model_filename or get_settings().model_high
        self._loaded_filename: str | None = None
        self._loaded_option: SeparationOption | None = None
        self.model_dir = model_dir or get_settings().model_dir
        self._separator: Separator | None = None
        # The loaded model and its output directory are shared state, so serialise separations.
        self._lock = threading.Lock()

    @property
    def loaded_model(self) -> str | None:
        """The model file loaded now, or None before the first separation."""
        return self._loaded_filename

    def _option_for(self, quality: str) -> SeparationOption:
        """The registry option for ``quality``; the model file of "fast" and "high" can be swapped by the settings."""
        option = get_option(quality)
        if quality == QUALITY_FAST:
            return replace(option, model=self.model_filename)
        if quality == QUALITY_HIGH:
            return replace(option, model=self.high_model_filename)
        return option

    def _load(self, output_dir: str, option: SeparationOption) -> Separator:
        model_filename = option.model
        # Only one model is kept in memory; switching quality reloads (the 4 GB GPU can't hold both).
        if self._separator is None or self._loaded_filename != model_filename or self._loaded_option != option:
            logger.info("Loading separation model %s (models cached in %s)", model_filename, self.model_dir)
            if model_filename.endswith(".onnx"):
                preload_onnx_cuda_libraries()
            self._separator = Separator(
                output_dir=output_dir,
                output_format=OUTPUT_FORMAT,
                model_file_dir=self.model_dir,
                **separator_options(option=option),
            )
            self._separator.load_model(model_filename=model_filename)
            self._loaded_filename = model_filename
            self._loaded_option = option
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

        option = self._option_for(quality)
        os.makedirs(output_dir, exist_ok=True)
        try:
            with tempfile.TemporaryDirectory() as pad_dir, self._lock:
                separator = self._load(output_dir, option)
                separator.separate(
                    self._padded_if_short(audio_path, pad_dir),
                    # an instrumental model calls the backing "Instrumental", the Mel-Band model "Other"
                    custom_output_names={
                        "Vocals": VOCALS_NAME,
                        "Instrumental": ACCOMPANIMENT_NAME,
                        "Other": ACCOMPANIMENT_NAME,
                    },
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

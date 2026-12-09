"""
Audio separation engine for the Karaoke System.

Splits a song into vocals and accompaniment with audio-separator (PyTorch / ONNX),
which replaces Spleeter and its TensorFlow 2.12 / Python < 3.12 pins.
"""

import contextlib
import os
import subprocess
import tempfile
import threading
import time
from collections import deque
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TypedDict

import numpy as np
import onnxruntime
import soundfile
from audio_separator.separator import Separator

from settings import get_settings
from shared import config
from shared.separation_options import DEFAULT_OPTION, SeparationOption, get_option
from shared.utils.audio_decode import (
    SECONDS_PER_MINUTE,
    AudioTruncatedError,
    check_length,
    decode_to_wav,
    source_duration,
)
from shared.utils.logger import logger

QUALITY_FAST = "fast"
QUALITY_HIGH = "high"
MIN_SECONDS = 1.0  # the RoFormer STFT fails on inputs shorter than its window, so shorter clips are padded with silence
OUTPUT_FORMAT = "MP3"

VOCALS_NAME = "vocals"
ACCOMPANIMENT_NAME = "accompaniment"


MAX_RUNS = 100  # runs kept in memory; older ones are dropped
BYTES_PER_MB = 1024 * 1024
SLOW_FACTOR = 3.0  # a run this many times slower than the expected rate is logged as a warning
NVIDIA_SMI_TIMEOUT_SECONDS = 5


def log_failure(what: str, err: Exception) -> None:
    """Log a failed separation by its class (at ERROR); the traceback, whose text can hold a path, only at DEBUG."""
    logger.error("%s (%s)", what, type(err).__name__)
    logger.debug("%s: detail", what, exc_info=err)


class SeparationError(Exception):
    """Raised when audio cannot be separated."""


@dataclass(frozen=True)
class SeparationRun:
    """
    What one separation cost: the option it used, the wall-clock seconds and the peak GPU memory (None without CUDA).

    ``audio_seconds`` is the length of the input and ``seconds_per_audio_minute`` the cost per minute of it, so runs of
    different songs can be compared; both are None when the input's length cannot be read.
    """

    quality: str
    model: str
    overlap: int
    half_precision: str
    seconds: float
    peak_vram_mb: float | None
    audio_seconds: float | None = None
    seconds_per_audio_minute: float | None = None


def reset_gpu_peak() -> None:
    """Start measuring peak GPU memory from now. Does nothing without CUDA."""
    import torch

    if torch.cuda.is_available():
        torch.cuda.reset_peak_memory_stats()


def gpu_peak_mb() -> float | None:
    """Peak GPU memory reserved by PyTorch since ``reset_gpu_peak``, in MB, or None without CUDA.

    ONNX Runtime models (the "fast" option) allocate outside PyTorch, so for them this is only what PyTorch holds.
    """
    import torch

    if not torch.cuda.is_available():
        return None
    return float(torch.cuda.max_memory_reserved()) / BYTES_PER_MB


def gpu_processes() -> str | None:
    """The processes using the GPU now, one ``pid, name, memory`` per line, or None if nvidia-smi cannot say."""
    try:
        done = subprocess.run(
            ["nvidia-smi", "--query-compute-apps=pid,process_name,used_memory", "--format=csv,noheader"],  # noqa: S607 - on the PATH of the GPU image
            capture_output=True,
            text=True,
            check=True,
            timeout=NVIDIA_SMI_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError):  # no nvidia-smi or no driver: nothing to report
        return None
    return done.stdout.strip() or None


def torch_device() -> tuple[str, str | None]:
    """The device PyTorch will use, as ``("cuda", gpu name)`` or ``("cpu", None)``."""
    import torch

    if torch.cuda.is_available():
        return "cuda", str(torch.cuda.get_device_name(0))
    return "cpu", None


def audio_length(audio_path: str) -> float | None:
    """The length of ``audio_path`` in seconds, or None if it cannot be read as audio."""
    try:
        return float(soundfile.info(audio_path).duration)
    except (soundfile.LibsndfileError, RuntimeError):
        return None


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
        self._runs: deque[SeparationRun] = deque(maxlen=MAX_RUNS)
        # The loaded model and its output directory are shared state, so serialise separations.
        self._lock = threading.Lock()

    @property
    def loaded_model(self) -> str | None:
        """The model file loaded now, or None before the first separation."""
        return self._loaded_filename

    @property
    def runs(self) -> list[SeparationRun]:
        """The latest successful runs, oldest first."""
        return list(self._runs)

    @property
    def last_run(self) -> SeparationRun | None:
        return self._runs[-1] if self._runs else None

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
            logger.info("Loading separation model %s", model_filename)
            device, gpu_name = torch_device()
            logger.info("Separation device: %s%s", device, f" ({gpu_name})" if gpu_name else "")
            if device == "cpu" and not get_settings().force_cpu:
                logger.warning(
                    "CUDA is not available but the CPU-only mode is off: separating on the CPU, which is far slower "
                    "(about 390 s per audio minute for melband). Check the container's GPU access."
                )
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

    def _record(
        self,
        quality: str,
        option: SeparationOption,
        seconds: float,
        audio_seconds: float | None,
        other_gpu_processes: str | None,
    ) -> None:
        rate = seconds / audio_seconds * SECONDS_PER_MINUTE if audio_seconds else None
        run = SeparationRun(
            quality, option.model, option.overlap, option.half_precision, seconds, gpu_peak_mb(), audio_seconds, rate
        )
        self._runs.append(run)
        logger.info(
            "Separated with %s: %.1f s, %s s of audio, %s s per audio minute, peak GPU memory %s MB",
            quality,
            seconds,
            None if audio_seconds is None else f"{audio_seconds:.1f}",
            None if rate is None else f"{rate:.1f}",
            run.peak_vram_mb,
        )
        self._warn_if_slow(quality, option, rate, other_gpu_processes)

    @staticmethod
    def _warn_if_slow(quality: str, option: SeparationOption, rate: float | None, other_gpu_processes: str | None) -> None:
        """Log a warning when ``rate`` is over SLOW_FACTOR times the option's expected rate (if it has one)."""
        expected = option.expected_seconds_per_audio_minute
        if rate is None or expected is None or rate <= SLOW_FACTOR * expected:
            return
        logger.warning(
            "Slow separation with %s: %.1f s per audio minute, expected about %.1f. GPU processes at its start: %s",
            quality,
            rate,
            expected,
            other_gpu_processes or "none found",
        )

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

    @staticmethod
    def _decoded(audio_path: str, work_dir: str) -> tuple[str, float | None]:
        """The source decoded to a WAV in ``work_dir`` (ffmpeg skips unreadable frames), and the length it should have.

        A source ffmpeg cannot decode is returned as it is, so the separator fails on it as before.
        """
        decoded = Path(work_dir) / "decoded.wav"
        if not decode_to_wav(audio_path, decoded):
            return audio_path, None
        claimed = source_duration(audio_path)
        return str(decoded), claimed if claimed is not None else audio_length(str(decoded))

    @staticmethod
    def _check_stems(output_dir: Path, expected: float | None) -> None:
        """Raise if a stem is shorter than the source: the audio could not be read to the end."""
        extension = OUTPUT_FORMAT.lower()
        for name in (VOCALS_NAME, ACCOMPANIMENT_NAME):
            length = source_duration(output_dir / f"{name}.{extension}")
            if length is not None:  # a stem that cannot be probed is no short stem; the stages after this report it
                check_length(expected, length, "audio")

    @staticmethod
    def _output_names(option: SeparationOption) -> dict[str, str]:
        """The file name (without extension) each stem of the model is written under."""
        if option.accompaniment_stems:  # a 4-stem model: keep each stem, they are mixed afterwards
            return {"Vocals": VOCALS_NAME, **{stem: stem.lower() for stem in option.accompaniment_stems}}
        # an instrumental model calls the backing "Instrumental", the Mel-Band model "Other"
        return {"Vocals": VOCALS_NAME, "Instrumental": ACCOMPANIMENT_NAME, "Other": ACCOMPANIMENT_NAME}

    @staticmethod
    def _mix_accompaniment(option: SeparationOption, output_dir: Path) -> None:
        """Sum the option's non-vocal stems into ``accompaniment.mp3``, deleting them unless the option keeps them."""
        extension = OUTPUT_FORMAT.lower()
        paths = [output_dir / f"{stem.lower()}.{extension}" for stem in option.accompaniment_stems]
        if not paths:
            return
        missing = [path.name for path in paths if not path.exists()]
        if missing:
            msg = f"Expected stems not found after separation: {', '.join(missing)}"
            raise SeparationError(msg)
        stems = [soundfile.read(path, dtype="float32", always_2d=True) for path in paths]
        rate = stems[0][1]
        length = min(len(data) for data, _ in stems)
        mix = sum((data[:length] for data, _ in stems), start=np.zeros((length, stems[0][0].shape[1]), dtype="float32"))
        soundfile.write(output_dir / f"{ACCOMPANIMENT_NAME}.{extension}", np.clip(mix, -1.0, 1.0), rate)
        if not option.keep_stems:
            for path in paths:
                path.unlink()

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
            msg = "Audio file not found"
            raise FileNotFoundError(msg)

        option = self._option_for(quality)
        length = audio_length(audio_path)
        cap = config.max_audio_seconds()  # longer audio is refused: a small compressed file can decode to hours
        if length is not None and length > cap:
            msg = f"Audio is {length / 60:.0f} minutes, longer than the {cap // 60} minute limit"
            raise SeparationError(msg)
        os.makedirs(output_dir, exist_ok=True)
        try:
            with tempfile.TemporaryDirectory() as pad_dir, self._lock:
                other_gpu_processes = gpu_processes()  # only logged if the run turns out slow, but must be taken now
                started = time.perf_counter()
                reset_gpu_peak()
                separator = self._load(output_dir, option)
                readable, expected = self._decoded(audio_path, pad_dir)
                separator.separate(
                    self._padded_if_short(readable, pad_dir),
                    custom_output_names=self._output_names(option),
                )
                self._mix_accompaniment(option, Path(output_dir))
                self._check_stems(Path(output_dir), expected)
                self._record(quality, option, time.perf_counter() - started, audio_length(audio_path), other_gpu_processes)
        except Exception as err:
            log_failure(f"Separation failed (quality {quality})", err)
            # our own errors name a stem, never a path; any other error is only named by its class
            own = isinstance(err, SeparationError | AudioTruncatedError)
            msg = f"Failed to separate audio ({err if own else type(err).__name__})"
            raise SeparationError(msg) from err

        extension = OUTPUT_FORMAT.lower()
        vocals = Path(output_dir) / f"{VOCALS_NAME}.{extension}"
        accompaniment = Path(output_dir) / f"{ACCOMPANIMENT_NAME}.{extension}"
        for stem in (vocals, accompaniment):
            if not stem.exists():
                msg = f"Expected output not found after separation: {stem.name}"
                raise SeparationError(msg)
        return str(vocals), str(accompaniment)

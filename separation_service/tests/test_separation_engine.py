"""Tests for the quality tiers of SeparationEngine (the separator itself is mocked)."""

from collections.abc import Iterator
from pathlib import Path
from typing import Protocol
from unittest.mock import MagicMock, patch

import numpy as np
import numpy.typing as npt
import pytest
import soundfile

import separation_engine
from separation_engine import (
    MAX_RUNS,
    QUALITY_FAST,
    SeparationEngine,
    SeparationError,
    gpu_peak_mb,
    preload_onnx_cuda_libraries,
    reset_gpu_peak,
)
from settings import DEFAULT_MODEL, DEFAULT_MODEL_HIGH
from shared import config
from shared.separation_options import SEPARATION_OPTIONS, SeparationOption, get_option
from shared.utils.synth_clip import write_wav

real_gpu_processes = separation_engine.gpu_processes  # the autouse fixture below replaces the module's


def _fake_separator(*_args: object, **kwargs: object) -> MagicMock:
    output_dir = Path(str(kwargs["output_dir"]))
    separator = MagicMock()
    separator.model_instance = MagicMock()

    def separate(*_a: object, **_k: object) -> None:
        for name in ("vocals", "accompaniment"):
            (Path(separator.output_dir) / f"{name}.mp3").write_bytes(b"x")

    separator.output_dir = output_dir
    separator.separate.side_effect = separate
    return separator


class _SeparatorFactory(Protocol):
    def __call__(self, *args: object, **kwargs: object) -> MagicMock: ...


def _recording(created: list[MagicMock]) -> _SeparatorFactory:
    """A Separator factory that keeps every fake it builds in ``created``."""

    def make(*args: object, **kwargs: object) -> MagicMock:
        created.append(_fake_separator(*args, **kwargs))
        return created[-1]

    return make


@pytest.fixture(autouse=True)
def _cpu_only_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ask for the CPU, so a load on a machine without CUDA logs no "CUDA is not available" warning of its own."""
    monkeypatch.setenv("FORCE_CPU_MODE", "true")


@pytest.fixture(autouse=True)
def _no_nvidia_smi() -> Iterator[None]:
    """Keep the tests from running nvidia-smi: they must give the same result on a machine with or without a GPU."""
    with patch("separation_engine.gpu_processes", return_value=None):
        yield


@pytest.fixture
def audio(tmp_path: Path) -> str:
    path = tmp_path / "in.mp3"
    path.write_bytes(b"x")
    return str(path)


def test_default_quality_uses_roformer(tmp_path: Path, audio: str) -> None:
    created: list[MagicMock] = []
    make = _recording(created)

    with patch("separation_engine.Separator", side_effect=make):
        SeparationEngine(model_dir=str(tmp_path)).separate(audio, str(tmp_path / "out"))
    created[0].load_model.assert_called_once_with(model_filename=DEFAULT_MODEL_HIGH)


def test_fast_quality_reloads_with_small_model(tmp_path: Path, audio: str) -> None:
    engine = SeparationEngine(model_dir=str(tmp_path))
    with patch("separation_engine.Separator", side_effect=_fake_separator) as separator_cls:
        engine.separate(audio, str(tmp_path / "a"))
        engine.separate(audio, str(tmp_path / "b"), quality=QUALITY_FAST)
        engine.separate(audio, str(tmp_path / "c"), quality=QUALITY_FAST)
    assert separator_cls.call_count == 2  # high, then fast; the repeat fast call reuses the loaded model
    assert engine.loaded_model == DEFAULT_MODEL


@pytest.mark.parametrize("quality", ["melband", "bsr368", "karaoke"])
def test_extra_qualities_load_their_own_model(tmp_path: Path, audio: str, quality: str) -> None:
    engine = SeparationEngine(model_dir=str(tmp_path))
    with patch("separation_engine.Separator", side_effect=_fake_separator):
        engine.separate(audio, str(tmp_path / "out"), quality=quality)
    assert engine.loaded_model == get_option(quality).model


def test_an_option_added_to_the_registry_runs_with_its_own_overlap(
    tmp_path: Path, audio: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The engine reads model and overlap from the registry row, so a new row needs no engine change."""
    monkeypatch.setitem(
        SEPARATION_OPTIONS, "custom", SeparationOption("custom", "custom.ckpt", overlap=5, half_precision="false")
    )
    monkeypatch.delenv("SEPARATION_OVERLAP", raising=False)
    monkeypatch.delenv("SEPARATION_HALF_PRECISION", raising=False)
    engine = SeparationEngine(model_dir=str(tmp_path))
    with patch("separation_engine.Separator", side_effect=_fake_separator) as separator_cls:
        engine.separate(audio, str(tmp_path / "out"), quality="custom")
    assert engine.loaded_model == "custom.ckpt"
    kwargs = separator_cls.call_args.kwargs
    assert kwargs["mdxc_params"]["overlap"] == 5
    assert kwargs["use_autocast"] is False


def test_the_overlap_environment_variable_still_overrides_every_option(
    tmp_path: Path, audio: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SEPARATION_OVERLAP", "7")
    with patch("separation_engine.Separator", side_effect=_fake_separator) as separator_cls:
        SeparationEngine(model_dir=str(tmp_path)).separate(audio, str(tmp_path / "out"), quality="melband")
    assert separator_cls.call_args.kwargs["mdxc_params"]["overlap"] == 7


def test_backing_stem_is_named_whatever_the_model_calls_it(tmp_path: Path, audio: str) -> None:
    """Instrumental models call it "Instrumental", the Mel-Band model "Other": both become accompaniment."""
    created: list[MagicMock] = []
    make = _recording(created)

    with patch("separation_engine.Separator", side_effect=make):
        SeparationEngine(model_dir=str(tmp_path)).separate(audio, str(tmp_path / "out"), quality="melband")
    names = created[0].separate.call_args.kwargs["custom_output_names"]
    assert names == {"Vocals": "vocals", "Instrumental": "accompaniment", "Other": "accompaniment"}


STEM_RATE = 44100
STEM_TONES = {"vocals": 220.0, "drums": 330.0, "bass": 110.0, "other": 440.0, "guitar": 550.0, "piano": 660.0}


def _tone(hz: float, amplitude: float = 0.2) -> npt.NDArray[np.float32]:
    t = np.arange(STEM_RATE) / STEM_RATE
    wave = (amplitude * np.sin(2 * np.pi * hz * t)).astype("float32")
    return np.stack([wave, wave], axis=1)


def _demucs_separator(stems: tuple[str, ...]) -> _SeparatorFactory:
    """A fake Demucs model: it writes a real tone for each stem it was asked to name, as audio-separator does."""

    def make(*_args: object, **kwargs: object) -> MagicMock:
        return _stem_writing_separator(stems, **kwargs)

    return make


_four_stem_separator = _demucs_separator(("Vocals", "Drums", "Bass", "Other"))
_six_stem_separator = _demucs_separator(("Vocals", "Drums", "Bass", "Guitar", "Piano", "Other"))


def _stem_writing_separator(stems: tuple[str, ...], **kwargs: object) -> MagicMock:
    separator = _fake_separator(**kwargs)

    def separate(_path: str, custom_output_names: dict[str, str]) -> None:
        for stem in stems:
            tone = _tone(STEM_TONES[stem.lower()])
            soundfile.write(Path(separator.output_dir) / f"{custom_output_names[stem]}.mp3", tone, STEM_RATE)

    separator.separate.side_effect = separate
    return separator


def _separate_with_demucs(tmp_path: Path, audio: str) -> tuple[Path, Path, Path]:
    out = tmp_path / "out"
    with patch("separation_engine.Separator", side_effect=_four_stem_separator):
        vocals, accompaniment = SeparationEngine(model_dir=str(tmp_path)).separate(audio, str(out), quality="htdemucs_ft")
    return out, Path(vocals), Path(accompaniment)


def test_a_four_stem_model_is_asked_for_each_stem_under_its_own_name(tmp_path: Path, audio: str) -> None:
    created: list[MagicMock] = []

    def make(*args: object, **kwargs: object) -> MagicMock:
        created.append(_four_stem_separator(*args, **kwargs))
        return created[-1]

    with patch("separation_engine.Separator", side_effect=make):
        SeparationEngine(model_dir=str(tmp_path)).separate(audio, str(tmp_path / "out"), quality="htdemucs_ft")
    names = created[0].separate.call_args.kwargs["custom_output_names"]
    assert names == {"Vocals": "vocals", "Drums": "drums", "Bass": "bass", "Other": "other"}


def test_the_accompaniment_is_the_three_non_vocal_stems_mixed(tmp_path: Path, audio: str) -> None:
    _, vocals, accompaniment = _separate_with_demucs(tmp_path, audio)

    assert (vocals.name, accompaniment.name) == ("vocals.mp3", "accompaniment.mp3")
    mixed, rate = soundfile.read(accompaniment, always_2d=True)
    assert rate == STEM_RATE
    expected = _tone(STEM_TONES["drums"]) + _tone(STEM_TONES["bass"]) + _tone(STEM_TONES["other"])
    mixed = mixed[: len(expected)]
    # MP3 is lossy and adds a little padding, so compare by the frequencies present rather than sample by sample
    spectrum = np.abs(np.fft.rfft(mixed[:STEM_RATE, 0]))
    peaks = {hz for hz in STEM_TONES.values() if spectrum[int(hz)] > 0.5 * spectrum.max()}
    assert peaks == {110.0, 330.0, 440.0}  # bass, drums and other are in; the vocals' 220 Hz is not
    assert np.abs(mixed).max() == pytest.approx(np.abs(expected).max(), rel=0.2)


def test_the_stems_that_were_mixed_are_not_left_in_the_output_directory(tmp_path: Path, audio: str) -> None:
    out, _, _ = _separate_with_demucs(tmp_path, audio)
    assert sorted(path.name for path in out.iterdir()) == ["accompaniment.mp3", "vocals.mp3"]


def test_a_missing_stem_fails_the_separation(tmp_path: Path, audio: str) -> None:
    def without_bass(*args: object, **kwargs: object) -> MagicMock:
        separator = _four_stem_separator(*args, **kwargs)
        write_all = separator.separate.side_effect

        def separate(path: str, custom_output_names: dict[str, str]) -> None:
            write_all(path, custom_output_names)
            (Path(separator.output_dir) / "bass.mp3").unlink()

        separator.separate.side_effect = separate
        return separator

    with patch("separation_engine.Separator", side_effect=without_bass), pytest.raises(SeparationError, match="bass"):
        SeparationEngine(model_dir=str(tmp_path)).separate(audio, str(tmp_path / "out"), quality="htdemucs_ft")


def _separate_with_six_stems(tmp_path: Path, audio: str) -> tuple[Path, Path, Path]:
    out = tmp_path / "out"
    with patch("separation_engine.Separator", side_effect=_six_stem_separator):
        vocals, accompaniment = SeparationEngine(model_dir=str(tmp_path)).separate(audio, str(out), quality="stems6")
    return out, Path(vocals), Path(accompaniment)


def test_a_six_stem_model_is_asked_for_each_stem_under_its_own_name(tmp_path: Path, audio: str) -> None:
    created: list[MagicMock] = []

    def make(*args: object, **kwargs: object) -> MagicMock:
        created.append(_six_stem_separator(*args, **kwargs))
        return created[-1]

    with patch("separation_engine.Separator", side_effect=make):
        SeparationEngine(model_dir=str(tmp_path)).separate(audio, str(tmp_path / "out"), quality="stems6")
    names = created[0].separate.call_args.kwargs["custom_output_names"]
    assert names == {
        "Vocals": "vocals",
        "Drums": "drums",
        "Bass": "bass",
        "Guitar": "guitar",
        "Piano": "piano",
        "Other": "other",
    }


def test_the_option_that_keeps_its_stems_leaves_each_one_beside_the_pair(tmp_path: Path, audio: str) -> None:
    out, vocals, accompaniment = _separate_with_six_stems(tmp_path, audio)

    assert (vocals.name, accompaniment.name) == ("vocals.mp3", "accompaniment.mp3")
    assert sorted(path.name for path in out.iterdir()) == [
        "accompaniment.mp3",
        "bass.mp3",
        "drums.mp3",
        "guitar.mp3",
        "other.mp3",
        "piano.mp3",
        "vocals.mp3",
    ]


def test_a_kept_stem_is_that_stem_alone_and_the_accompaniment_is_all_five(tmp_path: Path, audio: str) -> None:
    out, _, accompaniment = _separate_with_six_stems(tmp_path, audio)

    def peaks(path: Path) -> set[float]:
        spectrum = np.abs(np.fft.rfft(soundfile.read(path, always_2d=True)[0][:STEM_RATE, 0]))
        return {hz for hz in STEM_TONES.values() if spectrum[int(hz)] > 0.5 * spectrum.max()}

    assert peaks(out / "guitar.mp3") == {550.0}
    assert peaks(out / "piano.mp3") == {660.0}
    assert peaks(accompaniment) == {110.0, 330.0, 440.0, 550.0, 660.0}  # not the vocals' 220 Hz


def test_a_missing_kept_stem_fails_the_separation(tmp_path: Path, audio: str) -> None:
    def without_piano(*args: object, **kwargs: object) -> MagicMock:
        separator = _six_stem_separator(*args, **kwargs)
        write_all = separator.separate.side_effect

        def separate(path: str, custom_output_names: dict[str, str]) -> None:
            write_all(path, custom_output_names)
            (Path(separator.output_dir) / "piano.mp3").unlink()

        separator.separate.side_effect = separate
        return separator

    with patch("separation_engine.Separator", side_effect=without_piano), pytest.raises(SeparationError, match="piano"):
        SeparationEngine(model_dir=str(tmp_path)).separate(audio, str(tmp_path / "out"), quality="stems6")


def test_unknown_quality_is_rejected(tmp_path: Path, audio: str) -> None:
    with pytest.raises(ValueError, match="Unknown separation quality"):
        SeparationEngine(model_dir=str(tmp_path)).separate(audio, str(tmp_path / "out"), quality="ultra")


def test_short_audio_is_padded_before_separation(tmp_path: Path) -> None:
    short = tmp_path / "short.wav"
    soundfile.write(short, np.zeros((50, 1), dtype="float32"), 44100)
    seen: list[tuple[str, int]] = []  # the padded copy is deleted once separate() returns, so inspect it inside

    def make(*args: object, **kwargs: object) -> MagicMock:
        fake = _fake_separator(*args, **kwargs)
        write_outputs = fake.separate.side_effect

        def separate(path: str, **_k: object) -> None:
            seen.append((path, soundfile.info(path).frames))
            write_outputs()

        fake.separate.side_effect = separate
        return fake

    with patch("separation_engine.Separator", side_effect=make):
        SeparationEngine(model_dir=str(tmp_path)).separate(str(short), str(tmp_path / "out"))
    path, frames = seen[0]
    assert path != str(short)
    assert frames >= 44100


def test_preload_runs_when_cuda_provider_is_available() -> None:
    fake = MagicMock()
    fake.get_available_providers.return_value = ["CUDAExecutionProvider", "CPUExecutionProvider"]
    with patch("separation_engine.onnxruntime", fake):
        assert preload_onnx_cuda_libraries() is True
    fake.preload_dlls.assert_called_once_with()


def test_preload_skipped_on_cpu_only_install() -> None:
    fake = MagicMock()
    fake.get_available_providers.return_value = ["CPUExecutionProvider"]
    with patch("separation_engine.onnxruntime", fake):
        assert preload_onnx_cuda_libraries() is False
    fake.preload_dlls.assert_not_called()


def test_preload_skipped_when_onnxruntime_lacks_preload_dlls() -> None:
    fake = MagicMock(spec=["get_available_providers"])
    fake.get_available_providers.return_value = ["CUDAExecutionProvider"]
    with patch("separation_engine.onnxruntime", fake):
        assert preload_onnx_cuda_libraries() is False


def test_preload_failure_does_not_break_loading() -> None:
    fake = MagicMock()
    fake.get_available_providers.return_value = ["CUDAExecutionProvider"]
    fake.preload_dlls.side_effect = OSError("no libs")
    with patch("separation_engine.onnxruntime", fake):
        assert preload_onnx_cuda_libraries() is False


def test_preload_only_before_onnx_models(tmp_path: Path, audio: str) -> None:
    with (
        patch("separation_engine.Separator", side_effect=_fake_separator),
        patch("separation_engine.preload_onnx_cuda_libraries") as preload,
    ):
        engine = SeparationEngine(model_dir=str(tmp_path))
        engine.separate(audio, str(tmp_path / "o1"), quality=QUALITY_FAST)
        assert preload.call_count == 1
        engine.separate(audio, str(tmp_path / "o2"))  # the .ckpt RoFormer
        assert preload.call_count == 1


def test_separator_options_default_to_two_passes_and_half_precision_on_a_gpu() -> None:
    from separation_engine import separator_options
    from settings import DEFAULT_OVERLAP

    on_gpu = separator_options({}, cuda=True)
    assert on_gpu["use_autocast"] is True
    assert on_gpu["mdxc_params"]["overlap"] == DEFAULT_OVERLAP == 2
    assert separator_options({}, cuda=False)["use_autocast"] is False


@pytest.mark.parametrize(
    ("env", "overlap", "autocast"),
    [
        ({"SEPARATION_OVERLAP": "8"}, 8, True),
        ({"SEPARATION_OVERLAP": "0"}, 1, True),
        ({"SEPARATION_OVERLAP": "lots"}, 2, True),
        ({"SEPARATION_HALF_PRECISION": "false"}, 2, False),
        ({"SEPARATION_HALF_PRECISION": "true"}, 2, True),
    ],
)
def test_separator_options_from_the_environment(env: dict[str, str], overlap: int, *, autocast: bool) -> None:
    from separation_engine import separator_options

    options = separator_options(env, cuda=True)
    assert (options["mdxc_params"]["overlap"], options["use_autocast"]) == (overlap, autocast)


def test_the_separator_is_built_with_those_options(tmp_path: Path, audio: str) -> None:
    with (
        patch("separation_engine.Separator", side_effect=_fake_separator) as separator_cls,
        patch("separation_engine.separator_options", return_value={"use_autocast": True, "mdxc_params": {"overlap": 3}}),
    ):
        SeparationEngine(model_dir=str(tmp_path)).separate(audio, str(tmp_path / "out"))
    kwargs = separator_cls.call_args.kwargs
    assert (kwargs["use_autocast"], kwargs["mdxc_params"]) == (True, {"overlap": 3})


def _separate_once(tmp_path: Path, audio: str, quality: str = "melband") -> SeparationEngine:
    engine = SeparationEngine(model_dir=str(tmp_path))
    with patch("separation_engine.Separator", side_effect=_fake_separator):
        engine.separate(audio, str(tmp_path / "out"), quality=quality)
    return engine


def test_a_run_records_its_option_seconds_and_peak_gpu_memory(tmp_path: Path, audio: str) -> None:
    with (
        patch("separation_engine.time.perf_counter", side_effect=[10.0, 12.5]),
        patch("separation_engine.reset_gpu_peak") as reset,
        patch("separation_engine.gpu_peak_mb", return_value=812.0),
    ):
        engine = _separate_once(tmp_path, audio)
    reset.assert_called_once_with()
    run = engine.last_run
    assert run is not None
    assert (run.quality, run.model, run.seconds, run.peak_vram_mb) == ("melband", "vocals_mel_band_roformer.ckpt", 2.5, 812.0)
    assert (run.overlap, run.half_precision) == (get_option("melband").overlap, get_option("melband").half_precision)
    assert engine.runs == [run]


def test_runs_accumulate_and_only_the_latest_are_kept(tmp_path: Path, audio: str) -> None:
    engine = SeparationEngine(model_dir=str(tmp_path))
    with patch("separation_engine.Separator", side_effect=_fake_separator):
        for _ in range(MAX_RUNS + 3):
            engine.separate(audio, str(tmp_path / "out"), quality="fast")
        engine.separate(audio, str(tmp_path / "out"), quality="bsr368")
    assert len(engine.runs) == MAX_RUNS
    assert engine.runs[-1].quality == "bsr368"


def test_a_failed_run_is_not_recorded(tmp_path: Path, audio: str) -> None:
    engine = SeparationEngine(model_dir=str(tmp_path))
    with patch("separation_engine.Separator", side_effect=RuntimeError("boom")), pytest.raises(SeparationError):
        engine.separate(audio, str(tmp_path / "out"))
    assert engine.last_run is None
    assert engine.runs == []


def test_peak_gpu_memory_is_unknown_without_cuda() -> None:
    with patch("torch.cuda.is_available", return_value=False):
        reset_gpu_peak()
        assert gpu_peak_mb() is None


def test_peak_gpu_memory_is_the_reserved_peak_in_megabytes() -> None:
    with (
        patch("torch.cuda.is_available", return_value=True),
        patch("torch.cuda.reset_peak_memory_stats") as reset,
        patch("torch.cuda.max_memory_reserved", return_value=3 * 1024 * 1024),
    ):
        reset_gpu_peak()
        assert gpu_peak_mb() == 3.0
    reset.assert_called_once_with()


@pytest.fixture
def clip(tmp_path: Path) -> str:
    """A synthesised 6 second clip."""
    return str(write_wav(tmp_path / "clip.wav"))


def _timed_run(tmp_path: Path, audio: str, seconds: float, quality: str = "melband") -> tuple[SeparationEngine, MagicMock]:
    """One separation that takes ``seconds``; returns the engine and the mocked logger."""
    with patch("separation_engine.time.perf_counter", side_effect=[0.0, seconds]), patch("separation_engine.logger") as log:
        engine = _separate_once(tmp_path, audio, quality)
    return engine, log


def _messages(log_method: MagicMock) -> list[str]:
    """The formatted messages a mocked logger method was called with."""
    return [call.args[0] % call.args[1:] for call in log_method.call_args_list]


def test_a_run_records_the_audio_length_and_seconds_per_audio_minute(tmp_path: Path, clip: str) -> None:
    engine, _ = _timed_run(tmp_path, clip, seconds=1.5)
    run = engine.last_run
    assert run is not None
    assert run.audio_seconds == pytest.approx(6.0, abs=0.01)
    assert run.seconds_per_audio_minute == pytest.approx(15.0, abs=0.1)


def test_the_audio_length_is_unknown_when_the_file_cannot_be_read(tmp_path: Path, audio: str) -> None:
    run = _timed_run(tmp_path, audio, seconds=1.5)[0].last_run
    assert run is not None
    assert (run.audio_seconds, run.seconds_per_audio_minute) == (None, None)


def test_the_log_line_shows_the_audio_length_and_rate(tmp_path: Path, clip: str) -> None:
    _, log = _timed_run(tmp_path, clip, seconds=1.5)
    line = _messages(log.info)[-1]
    assert "6.0 s of audio" in line
    assert "15.0 s per audio minute" in line


def test_a_run_at_the_expected_rate_does_not_warn(tmp_path: Path, clip: str) -> None:
    _, log = _timed_run(tmp_path, clip, seconds=1.6)  # 16 s per minute, the melband's expected rate
    log.warning.assert_not_called()


def test_a_run_over_three_times_slower_than_expected_warns_and_names_the_rates(tmp_path: Path, clip: str) -> None:
    _, log = _timed_run(tmp_path, clip, seconds=6.0)  # 60 s per minute against 16 expected
    log.warning.assert_called_once()
    message = _messages(log.warning)[0]
    assert "60.0 s per audio minute" in message
    assert "16.0" in message


BENCHMARKED_QUALITIES = ("fast", "high", "melband", "bsr368", "htdemucs_ft")  # measured on the RTX A1000
TWO_STEM_QUALITIES = BENCHMARKED_QUALITIES[:4]  # the fake separator writes only vocals and accompaniment, no 4-stem files


def _expected_rate(quality: str) -> float:
    rate = get_option(quality).expected_seconds_per_audio_minute
    assert rate is not None
    return rate


@pytest.mark.parametrize("quality", BENCHMARKED_QUALITIES)
def test_a_benchmarked_option_carries_its_expected_rate(quality: str) -> None:
    assert _expected_rate(quality) > 0


@pytest.mark.parametrize("quality", TWO_STEM_QUALITIES)
def test_every_benchmarked_quality_warns_when_far_slower_than_its_option_expects(
    tmp_path: Path, clip: str, quality: str
) -> None:
    _, log = _timed_run(tmp_path, clip, seconds=12.0, quality=quality)  # 120 s per audio minute: slower than any quality here
    log.warning.assert_called_once()


@pytest.mark.parametrize("quality", TWO_STEM_QUALITIES)
def test_every_benchmarked_quality_is_quiet_at_its_expected_rate(tmp_path: Path, clip: str, quality: str) -> None:
    seconds = _expected_rate(quality) / 10.0  # the 6 s clip is a tenth of a minute
    _, log = _timed_run(tmp_path, clip, seconds=seconds, quality=quality)
    log.warning.assert_not_called()


def test_other_gpu_processes_are_logged_when_a_run_is_slow(tmp_path: Path, clip: str) -> None:
    listing = "4242, python, 2048 MiB"
    with patch("separation_engine.gpu_processes", return_value=listing):
        _, log = _timed_run(tmp_path, clip, seconds=6.0)
    assert any(listing in message for message in _messages(log.warning))


def test_gpu_processes_are_not_logged_when_a_run_is_on_pace(tmp_path: Path, clip: str) -> None:
    with patch("separation_engine.gpu_processes", return_value="4242, python, 2048 MiB"):
        _, log = _timed_run(tmp_path, clip, seconds=1.5)
    log.warning.assert_not_called()


def test_gpu_processes_come_from_nvidia_smi() -> None:
    done = MagicMock(stdout="4242, python, 2048 MiB\n")
    with patch("separation_engine.subprocess.run", return_value=done) as run:
        assert real_gpu_processes() == "4242, python, 2048 MiB"
    assert run.call_args.args[0][0] == "nvidia-smi"


def test_gpu_processes_are_unknown_without_nvidia_smi() -> None:
    with patch("separation_engine.subprocess.run", side_effect=FileNotFoundError):
        assert real_gpu_processes() is None


def _silent_flac(path: Path, seconds: int) -> str:
    """Synthesised silence: FLAC squeezes half an hour into a few dozen KB, so a small file can mean a lot of decoding."""
    rate = 8000
    soundfile.write(path, np.zeros(rate * seconds, dtype=np.int16), rate)
    return str(path)


def test_audio_over_the_length_cap_is_refused_before_a_model_is_loaded(tmp_path: Path) -> None:
    cap = config.max_audio_seconds()
    bomb = _silent_flac(tmp_path / "bomb.flac", cap + 1)
    assert Path(bomb).stat().st_size < 200_000
    with (
        patch("separation_engine.Separator", side_effect=_fake_separator) as separator_cls,
        pytest.raises(SeparationError, match="longer than"),
    ):
        SeparationEngine(model_dir=str(tmp_path)).separate(bomb, str(tmp_path / "out"))
    separator_cls.assert_not_called()


def test_audio_at_the_length_cap_is_separated(tmp_path: Path) -> None:
    audio = _silent_flac(tmp_path / "long.flac", config.max_audio_seconds())
    with patch("separation_engine.Separator", side_effect=_fake_separator) as separator_cls:
        SeparationEngine(model_dir=str(tmp_path)).separate(audio, str(tmp_path / "out"))
    separator_cls.assert_called_once()


def test_max_audio_seconds_sets_the_separators_length_cap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """One MAX_AUDIO_SECONDS, read by the API and the separator alike."""
    monkeypatch.setenv("MAX_AUDIO_SECONDS", "60")
    over = _silent_flac(tmp_path / "over.flac", 61)
    with (
        patch("separation_engine.Separator", side_effect=_fake_separator) as separator_cls,
        pytest.raises(SeparationError, match="longer than the 1 minute limit"),
    ):
        SeparationEngine(model_dir=str(tmp_path)).separate(over, str(tmp_path / "out"))
    separator_cls.assert_not_called()
    at_cap = _silent_flac(tmp_path / "at.flac", 60)
    with patch("separation_engine.Separator", side_effect=_fake_separator):
        SeparationEngine(model_dir=str(tmp_path)).separate(at_cap, str(tmp_path / "out"))

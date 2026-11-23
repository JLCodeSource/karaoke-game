"""Tests for the quality tiers of SeparationEngine (the separator itself is mocked)."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
import soundfile

from separation_engine import QUALITY_FAST, SeparationEngine, preload_onnx_cuda_libraries
from settings import DEFAULT_MODEL, DEFAULT_MODEL_HIGH, EXTRA_QUALITY_MODELS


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


@pytest.fixture
def audio(tmp_path: Path) -> str:
    path = tmp_path / "in.mp3"
    path.write_bytes(b"x")
    return str(path)


def test_default_quality_uses_roformer(tmp_path: Path, audio: str) -> None:
    created: list[MagicMock] = []

    def make(*args: object, **kwargs: object) -> MagicMock:
        created.append(_fake_separator(*args, **kwargs))
        return created[-1]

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


@pytest.mark.parametrize(("quality", "model"), sorted(EXTRA_QUALITY_MODELS.items()))
def test_extra_qualities_load_their_own_model(tmp_path: Path, audio: str, quality: str, model: str) -> None:
    engine = SeparationEngine(model_dir=str(tmp_path))
    with patch("separation_engine.Separator", side_effect=_fake_separator):
        engine.separate(audio, str(tmp_path / "out"), quality=quality)
    assert engine.loaded_model == model


def test_extra_qualities_are_the_listen_test_models() -> None:
    assert set(EXTRA_QUALITY_MODELS) == {"melband", "bsr368"}


def test_backing_stem_is_named_whatever_the_model_calls_it(tmp_path: Path, audio: str) -> None:
    """Instrumental models call it "Instrumental", the Mel-Band model "Other": both become accompaniment."""
    created: list[MagicMock] = []

    def make(*args: object, **kwargs: object) -> MagicMock:
        created.append(_fake_separator(*args, **kwargs))
        return created[-1]

    with patch("separation_engine.Separator", side_effect=make):
        SeparationEngine(model_dir=str(tmp_path)).separate(audio, str(tmp_path / "out"), quality="melband")
    names = created[0].separate.call_args.kwargs["custom_output_names"]
    assert names == {"Vocals": "vocals", "Instrumental": "accompaniment", "Other": "accompaniment"}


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

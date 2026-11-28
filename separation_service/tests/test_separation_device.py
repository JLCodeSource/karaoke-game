"""The separation service says which device it runs on: in the log at model load and in /health (torch.cuda faked)."""

import logging
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from separation_engine import SeparationEngine
from shared.separation_options import get_option
from shared.utils.logger import logger


@pytest.fixture
def captured(caplog: pytest.LogCaptureFixture) -> Iterator[pytest.LogCaptureFixture]:
    """The project logger does not propagate, so hand it pytest's capture handler."""
    logger.addHandler(caplog.handler)
    caplog.set_level(logging.INFO, logger=logger.name)
    yield caplog
    logger.removeHandler(caplog.handler)


def load_model(tmp_path: Path) -> None:
    with patch("separation_engine.Separator", return_value=MagicMock()):
        SeparationEngine(model_dir=str(tmp_path))._load(str(tmp_path), get_option("fast"))  # noqa: SLF001 - the load is the unit


@pytest.mark.usefixtures("cuda_present")
def test_model_load_logs_the_cuda_device(gpu_name: str, tmp_path: Path, captured: pytest.LogCaptureFixture) -> None:
    load_model(tmp_path)
    messages = [r.getMessage() for r in captured.records if r.levelno == logging.INFO]
    assert any("cuda" in m and gpu_name in m for m in messages)


def warnings_logged(captured: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in captured.records if r.levelno == logging.WARNING]


@pytest.mark.usefixtures("cuda_absent")
def test_model_load_warns_when_a_gpu_image_has_no_cuda(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, captured: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("FORCE_CPU_MODE", "false")
    load_model(tmp_path)
    assert any("CUDA is not available" in m and "CPU" in m for m in warnings_logged(captured))


@pytest.mark.usefixtures("cuda_present")
def test_model_load_does_not_warn_when_cuda_is_available(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, captured: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("FORCE_CPU_MODE", "false")
    load_model(tmp_path)
    assert not any("CUDA" in m for m in warnings_logged(captured))


@pytest.mark.usefixtures("cuda_absent")
def test_model_load_does_not_warn_in_cpu_only_mode(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, captured: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("FORCE_CPU_MODE", "true")  # the CPU image asks for the CPU, so there is nothing to warn about
    load_model(tmp_path)
    assert not any("CUDA" in m for m in warnings_logged(captured))

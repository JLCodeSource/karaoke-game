"""Each separation_service setting: its default, and what its environment variable changes."""

import pytest

from settings import (
    DEFAULT_HALF_PRECISION,
    DEFAULT_HOST,
    DEFAULT_MAX_CONCURRENT,
    DEFAULT_MODEL,
    DEFAULT_MODEL_DIR,
    DEFAULT_MODEL_HIGH,
    DEFAULT_OVERLAP,
    DEFAULT_PORT,
    Settings,
    get_settings,
)
from shared.config import (
    ACCOMPANIMENT_BUCKET,
    AUDIO_COMMANDS_TOPIC,
    SEPARATED_EVENTS_TOPIC,
    SOURCE_BUCKET,
    VOCALS_BUCKET,
)

CASES: list[tuple[str, str, object, str, object]] = [
    # (field, environment variable, default, env value, parsed value)
    ("host", "HOST", DEFAULT_HOST, "0.0.0.0", "0.0.0.0"),  # noqa: S104
    ("port", "PORT", DEFAULT_PORT, "5123", 5123),
    ("model", "SEPARATION_MODEL", DEFAULT_MODEL, "small.onnx", "small.onnx"),
    ("model_high", "SEPARATION_MODEL_HIGH", DEFAULT_MODEL_HIGH, "big.ckpt", "big.ckpt"),
    ("model_dir", "AUDIO_SEPARATOR_MODEL_DIR", DEFAULT_MODEL_DIR, "/models", "/models"),
    ("overlap", "SEPARATION_OVERLAP", DEFAULT_OVERLAP, "8", 8),
    ("half_precision", "SEPARATION_HALF_PRECISION", DEFAULT_HALF_PRECISION, " TRUE ", "true"),
    ("force_cpu", "FORCE_CPU_MODE", False, "TRUE", True),
    ("vocal_bucket", "VOCAL_BUCKET", VOCALS_BUCKET, "v", "v"),
    ("accompaniment_bucket", "ACCOMPANIMENT_BUCKET", ACCOMPANIMENT_BUCKET, "a", "a"),
    ("source_bucket", "SOURCE_BUCKET", SOURCE_BUCKET, "s", "s"),
    ("event_topic", "SEPARATED_EVENT_TOPIC", SEPARATED_EVENTS_TOPIC, "events", "events"),
    ("command_topic", "AUDIO_COMMAND_TOPIC", AUDIO_COMMANDS_TOPIC, "commands", "commands"),
    ("max_concurrent", "MAX_CONCURRENT_SEPARATIONS", DEFAULT_MAX_CONCURRENT, "2", 2),
]


def test_every_setting_has_a_case() -> None:
    assert {field for field, *_ in CASES} == set(Settings.__dataclass_fields__)


@pytest.mark.parametrize(("field", "_var", "default", "_value", "_parsed"), CASES)
def test_default(field: str, _var: str, default: object, _value: str, _parsed: object) -> None:  # noqa: PT019
    assert getattr(get_settings({}), field) == default


@pytest.mark.parametrize(("field", "var", "_default", "value", "parsed"), CASES)
def test_environment_variable(field: str, var: str, _default: object, value: str, parsed: object) -> None:
    assert getattr(get_settings({var: value}), field) == parsed


def test_the_process_environment_is_read_on_each_call(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SEPARATION_MODEL", "one.onnx")
    assert get_settings().model == "one.onnx"
    monkeypatch.setenv("SEPARATION_MODEL", "two.onnx")
    assert get_settings().model == "two.onnx"


@pytest.mark.parametrize(("raw", "overlap"), [("0", 1), ("-3", 1), ("lots", DEFAULT_OVERLAP), ("", DEFAULT_OVERLAP)])
def test_overlap_is_at_least_one_and_falls_back_when_not_a_number(raw: str, overlap: int) -> None:
    assert get_settings({"SEPARATION_OVERLAP": raw}).overlap == overlap


@pytest.mark.parametrize("raw", ["false", "1", "", "yes"])
def test_force_cpu_is_only_the_word_true(raw: str) -> None:
    assert get_settings({"FORCE_CPU_MODE": raw}).force_cpu is False

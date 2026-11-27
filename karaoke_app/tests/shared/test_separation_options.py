"""The separation options registry: which models can separate a song, and with what settings."""

import pytest

from shared.separation_options import (
    DEFAULT_OPTION,
    SEPARATION_OPTIONS,
    UnknownSeparationOptionError,
    get_option,
    option_names,
)


def test_the_registry_holds_the_listen_test_choices_in_order() -> None:
    assert option_names() == ("fast", "high", "melband", "bsr368")


def test_high_is_the_default_option() -> None:
    assert DEFAULT_OPTION == "high"
    assert get_option(DEFAULT_OPTION).model == "model_bs_roformer_ep_317_sdr_12.9755.ckpt"


@pytest.mark.parametrize(
    ("name", "model"),
    [
        ("fast", "UVR-MDX-NET-Inst_HQ_3.onnx"),
        ("melband", "vocals_mel_band_roformer.ckpt"),
        ("bsr368", "model_bs_roformer_ep_368_sdr_12.9628.ckpt"),
    ],
)
def test_each_option_names_its_model_file(name: str, model: str) -> None:
    assert get_option(name).model == model


@pytest.mark.parametrize("name", option_names())
def test_each_option_carries_overlap_and_precision(name: str) -> None:
    option = get_option(name)
    assert option.name == name
    assert option.overlap >= 1
    assert option.half_precision in {"auto", "true", "false"}
    assert SEPARATION_OPTIONS[name] is option


def test_an_unknown_option_is_rejected_with_the_choices() -> None:
    with pytest.raises(
        UnknownSeparationOptionError, match=r"Unknown separation quality: 'ultra'.*'fast', 'high', 'melband', 'bsr368'"
    ):
        get_option("ultra")

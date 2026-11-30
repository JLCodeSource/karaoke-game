"""The separation options registry: which models can separate a song, and with what settings."""

import pytest

from shared import separation_options
from shared.separation_options import (
    DEFAULT_OPTION,
    SEPARATION_OPTIONS,
    UnknownSeparationOptionError,
    get_option,
    option_names,
)


def test_the_registry_holds_the_listen_test_choices_in_order() -> None:
    assert option_names() == ("fast", "high", "melband", "bsr368", "htdemucs_ft", "stems6", "karaoke")


def test_high_is_the_default_option() -> None:
    assert DEFAULT_OPTION == "high"
    assert get_option(DEFAULT_OPTION).model == "model_bs_roformer_ep_317_sdr_12.9755.ckpt"


@pytest.mark.parametrize(
    ("name", "model"),
    [
        ("fast", "UVR-MDX-NET-Inst_HQ_3.onnx"),
        ("melband", "vocals_mel_band_roformer.ckpt"),
        ("bsr368", "model_bs_roformer_ep_368_sdr_12.9628.ckpt"),
        ("htdemucs_ft", "htdemucs_ft.yaml"),
        ("stems6", "htdemucs_6s.yaml"),
        ("karaoke", "mel_band_roformer_karaoke_aufr33_viperx_sdr_10.1956.ckpt"),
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


def test_htdemucs_ft_builds_its_accompaniment_from_the_three_non_vocal_stems() -> None:
    assert get_option("htdemucs_ft").accompaniment_stems == ("Drums", "Bass", "Other")


def test_stems6_mixes_five_stems_into_its_accompaniment_and_keeps_each_of_them() -> None:
    option = get_option("stems6")
    assert option.accompaniment_stems == ("Drums", "Bass", "Guitar", "Piano", "Other")
    assert option.keep_stems is True


@pytest.mark.parametrize("name", [name for name in option_names() if name != "stems6"])
def test_the_other_options_keep_no_separate_stems(name: str) -> None:
    assert get_option(name).keep_stems is False


@pytest.mark.parametrize("name", [name for name in option_names() if name not in {"htdemucs_ft", "stems6"}])
def test_models_with_an_accompaniment_stem_of_their_own_sum_nothing(name: str) -> None:
    assert get_option(name).accompaniment_stems == ()


def test_an_unknown_option_is_rejected_with_the_choices() -> None:
    with pytest.raises(
        UnknownSeparationOptionError,
        match=r"Unknown separation quality: 'ultra'.*'fast', 'high', 'melband', 'bsr368', 'htdemucs_ft', 'stems6', 'karaoke'",
    ):
        get_option("ultra")


def test_each_options_stems_have_their_own_object_keys() -> None:
    assert separation_options.stem_key("song", "melband", "vocals") == "song_melband_vocals.mp3"
    assert separation_options.stem_key("song", "high", "accompaniment") == "song_high_accompaniment.mp3"


def test_stems_made_before_options_were_kept_have_the_plain_keys() -> None:
    assert separation_options.stem_key("song", None, "vocals") == "song_vocals.mp3"
    assert separation_options.stem_key("song", None, "accompaniment") == "song_accompaniment.mp3"


def test_stems_that_came_with_the_upload_are_an_option_of_their_own() -> None:
    assert separation_options.SUPPLIED_OPTION == "supplied"
    assert separation_options.stem_key("song", separation_options.SUPPLIED_OPTION, "vocals") == "song_supplied_vocals.mp3"

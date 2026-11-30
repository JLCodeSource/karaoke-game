"""The separation options: which model separates a song, and how hard it works.

A registry of data, shared by the game server (to validate the choice a client makes) and the separation service
(to run it). Adding a model means adding one row here. The listen test of 23 Nov (4 songs, blind, 1-5 for vocals /
backing) gave "high" 4.0 / 4.0 (the default), "melband" 4.25 / 4.0 (the fastest of the good ones), "bsr368" 4.0 / 4.0,
"htdemucs_ft" 3.75 / 3.75 (4 stems: drums, bass and other are mixed into the accompaniment; 28 s and 1.4 GB per
60 s of audio on the RTX A1000) and "fast" 2.75 / 2.5 (an instrumental model whose vocals are the residual, kept as the
lightest option).

``overlap`` is the number of passes per chunk of a RoFormer model (audio-separator's own default of 8 took 755 s per
minute of audio on the RTX A1000, 2 took 163 s). ``half_precision`` is "auto" (on when CUDA is available), "true" or
"false".

``expected_seconds_per_audio_minute`` is the benchmarked rate on the RTX A1000 (3 minutes of synthesised audio, 3 runs,
under the GPU lock, 30 Nov 2026): high 26.3-28.1 s (peak 2.0 GB), bsr368 28.2-28.7 s (2.0 GB), fast 7.5-7.8 s warm
(0.1 GB), melband 15-17 s (pf-dzv), htdemucs_ft 28 s (listen test). The separation engine warns when a run is more than
three times slower. An option without a rate (stems6) is never called slow.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class SeparationOption:
    name: str
    model: str  # a filename listed by `audio-separator --list_models`
    overlap: int
    half_precision: str
    # Empty: the model writes the accompaniment itself. Otherwise the model's own names for the stems (as
    # audio-separator labels them) that are mixed into it, as for a 4-stem Demucs model.
    accompaniment_stems: tuple[str, ...] = ()
    # Keep each of ``accompaniment_stems`` as a file of its own too (stored beside the accompaniment), for a stem mixer.
    keep_stems: bool = False
    # Seconds of work per minute of audio on the 4 GB RTX A1000, as benchmarked. A run more than SLOW_FACTOR times
    # slower is logged as a warning. None: no measured rate yet, so the option's runs are never called slow.
    expected_seconds_per_audio_minute: float | None = None


DEFAULT_OPTION = "high"
SUPPLIED_OPTION = "supplied"  # not a model: the stems that came with the upload

SEPARATION_OPTIONS: dict[str, SeparationOption] = {
    option.name: option
    for option in (
        SeparationOption("fast", "UVR-MDX-NET-Inst_HQ_3.onnx", 2, "auto", expected_seconds_per_audio_minute=7.7),
        SeparationOption(
            "high", "model_bs_roformer_ep_317_sdr_12.9755.ckpt", 2, "auto", expected_seconds_per_audio_minute=27.0
        ),
        SeparationOption("melband", "vocals_mel_band_roformer.ckpt", 2, "auto", expected_seconds_per_audio_minute=16.0),
        SeparationOption(
            "bsr368", "model_bs_roformer_ep_368_sdr_12.9628.ckpt", 2, "auto", expected_seconds_per_audio_minute=28.5
        ),
        SeparationOption(
            "htdemucs_ft",
            "htdemucs_ft.yaml",
            overlap=2,
            half_precision="auto",
            accompaniment_stems=("Drums", "Bass", "Other"),
            expected_seconds_per_audio_minute=28.0,
        ),
        SeparationOption(
            "stems6",
            "htdemucs_6s.yaml",
            overlap=2,
            half_precision="auto",
            accompaniment_stems=("Drums", "Bass", "Guitar", "Piano", "Other"),
            keep_stems=True,
        ),
        # Lead versus backing: "Vocals" is the lead voice alone and "Instrumental" is the music plus the backing vocals
        # and covers, so the accompaniment keeps the harmonies for a sing-along.
        SeparationOption(
            "karaoke", "mel_band_roformer_karaoke_aufr33_viperx_sdr_10.1956.ckpt", overlap=2, half_precision="auto"
        ),
    )
}


class UnknownSeparationOptionError(ValueError):
    """Raised for a separation option that is not in the registry."""


def option_names() -> tuple[str, ...]:
    return tuple(SEPARATION_OPTIONS)


def get_option(name: str) -> SeparationOption:
    """The option called ``name``, or UnknownSeparationOptionError listing the choices."""
    try:
        return SEPARATION_OPTIONS[name]
    except KeyError:
        choices = ", ".join(repr(known) for known in SEPARATION_OPTIONS)
        msg = f"Unknown separation quality: {name!r} (use one of {choices})"
        raise UnknownSeparationOptionError(msg) from None


def stem_key(song_id: str, option: str | None, part: str) -> str:
    """The object key of one option's ``part`` ("vocals" or "accompaniment") of a song.

    ``option`` None is a song's stems from before options were kept: they have no option in the key.
    """
    infix = f"_{option}" if option else ""
    return f"{song_id}{infix}_{part}.mp3"

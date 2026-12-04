"""The separation service's old file-to-file API is gone: the service separates through StemSeparator only."""

import pytest

import separation_service

# separate_vocals and its helpers were deprecated, warned on every call, and nothing outside their own tests used them.
REMOVED = ("separate_vocals", "_convert_wav_to_mp3", "_get_separator")


@pytest.mark.parametrize("name", REMOVED)
def test_legacy_separation_api_is_removed(name: str) -> None:
    assert not hasattr(separation_service, name)

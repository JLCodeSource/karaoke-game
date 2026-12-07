"""The notes service's standalone extraction functions are gone: melody extraction runs through the command handler."""

import pytest

import notes_service

# Nothing outside their own tests called these. extract_melody also passed its output path as the bucket and always
# returned [] (pf-4m2).
REMOVED = ("extract_melody", "extract_melody_standalone")


@pytest.mark.parametrize("name", REMOVED)
def test_legacy_notes_api_is_removed(name: str) -> None:
    assert not hasattr(notes_service, name)

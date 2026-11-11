from shared.schemas.lyrics_event import LyricsEvent, LyricsEventStatus


def test_lyrics_event_valid() -> None:
    event = LyricsEvent(
        song_id="abc123",
        user_id="user42",
        status=LyricsEventStatus.COMPLETE,
        language="en",
        error=None,
        request_id="req-003",
        version="1.0",
    )
    assert event.song_id == "abc123"
    assert event.user_id == "user42"
    assert event.status == "complete"
    assert event.language == "en"
    assert event.error is None
    assert event.request_id == "req-003"
    assert event.version == "1.0"

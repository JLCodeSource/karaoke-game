import time

from shared.schemas.separated_event import SeparatedEvent, SeparatedEventStatus


def test_separated_event_valid() -> None:
    event = SeparatedEvent(
        song_id="abc123",
        user_id="user42",
        status=SeparatedEventStatus.COMPLETE,
        error=None,
        request_id="req-008",
        version="1.0",
    )
    assert event.song_id == "abc123"
    assert event.user_id == "user42"
    assert event.status == "complete"
    assert event.error is None
    assert event.request_id == "req-008"
    assert event.version == "1.0"


def test_timestamps_default_to_creation_time_not_import_time() -> None:
    first = SeparatedEvent(song_id="a")
    time.sleep(0.01)
    second = SeparatedEvent(song_id="b")
    assert second.timestamp > first.timestamp

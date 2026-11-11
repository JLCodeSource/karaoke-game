from shared.schemas.melody_event import MelodyEvent, MelodyEventStatus


def test_melody_event_valid() -> None:
    event = MelodyEvent(
        song_id="abc123",
        user_id="user42",
        melody=[{"one": 1, "two": 2, "three": 3}],
        midi_minio_key="melody-midi-key-123",
        json_minio_key="melody-json-key-456",
        status=MelodyEventStatus.COMPLETE,
        error=None,
        request_id="req-007",
        version="1.0",
    )
    assert event.song_id == "abc123"
    assert event.user_id == "user42"
    assert event.melody == [{"one": 1, "two": 2, "three": 3}]
    assert event.midi_minio_key == "melody-midi-key-123"
    assert event.json_minio_key == "melody-json-key-456"
    assert event.status == MelodyEventStatus.COMPLETE
    assert event.error is None
    assert event.request_id == "req-007"
    assert event.version == "1.0"

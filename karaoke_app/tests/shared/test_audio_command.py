from shared.schemas.audio_command import (
    AudioListeningCommand,
    AudioListeningCommandType,
    AudioProcessingCommand,
    AudioProcessingCommandType,
)


def test_audio_processing_command_valid() -> None:
    cmd = AudioProcessingCommand(
        song_id="abc123",
        user_id="user42",
        command=AudioProcessingCommandType.SPLIT,
        params={"foo": "bar"},
        request_id="req-001",
    )
    assert cmd.song_id == "abc123"
    assert cmd.user_id == "user42"
    assert cmd.command == AudioProcessingCommandType.SPLIT
    assert isinstance(cmd.params, dict)
    assert cmd.params.get("foo") == "bar"
    assert cmd.request_id == "req-001"


def test_audio_listening_command_valid() -> None:
    cmd = AudioListeningCommand(
        song_id="abc123", user_id="user42", command=AudioListeningCommandType.PLAY, params={"volume": 80}, request_id="req-002"
    )
    assert cmd.song_id == "abc123"
    assert cmd.user_id == "user42"
    assert cmd.command == AudioListeningCommandType.PLAY
    assert cmd.params is not None
    assert cmd.params.get("volume") == 80
    assert cmd.request_id == "req-002"

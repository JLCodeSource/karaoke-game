"""RedpandaPublisher connects lazily and sends the model as JSON."""

import json
from typing import ClassVar

import pytest

import publisher as publisher_module
from publisher import RedpandaPublisher
from shared.schemas.audio_command import AudioProcessingCommand, AudioProcessingCommandType


class FakeClient:
    instances: ClassVar[list["FakeClient"]] = []

    def __init__(self) -> None:
        self.connected = 0
        self.sent: list[tuple[str, str, str]] = []
        self.partitions: list[int | None] = []
        self.disconnected = False
        FakeClient.instances.append(self)

    async def connect(self) -> None:
        self.connected += 1

    async def send_message(self, topic: str, message: str, key: str, partition: int | None = None) -> bool:
        self.sent.append((topic, message, key))
        self.partitions.append(partition)
        return True

    async def disconnect(self) -> None:
        self.disconnected = True


@pytest.mark.asyncio
async def test_publish_connects_once_and_sends_json(monkeypatch: pytest.MonkeyPatch) -> None:
    FakeClient.instances.clear()
    monkeypatch.setattr(publisher_module, "RedpandaClient", FakeClient)
    publisher = RedpandaPublisher()
    command = AudioProcessingCommand(song_id="s", command=AudioProcessingCommandType.SPLIT)
    await publisher.publish("audio-commands", command, key="s")
    await publisher.publish("audio-commands", command, key="s")

    (client,) = FakeClient.instances
    assert client.connected == 1
    assert len(client.sent) == 2
    topic, body, key = client.sent[0]
    assert (topic, key) == ("audio-commands", "s")
    assert json.loads(body)["command"] == "split"


@pytest.mark.asyncio
async def test_close_disconnects_and_allows_reuse(monkeypatch: pytest.MonkeyPatch) -> None:
    FakeClient.instances.clear()
    monkeypatch.setattr(publisher_module, "RedpandaClient", FakeClient)
    publisher = RedpandaPublisher()
    await publisher.close()  # nothing to close yet
    command = AudioProcessingCommand(song_id="s", command=AudioProcessingCommandType.SPLIT)
    await publisher.publish("t", command, key="s")
    await publisher.close()
    assert FakeClient.instances[0].disconnected
    await publisher.publish("t", command, key="s")
    assert len(FakeClient.instances) == 2

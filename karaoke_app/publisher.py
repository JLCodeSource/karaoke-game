"""Publishing commands and events to Redpanda from the API."""

from typing import Protocol

from pydantic import BaseModel

from shared.utils.redpanda import RedpandaClient


class Publisher(Protocol):
    async def publish(self, topic: str, message: BaseModel, key: str) -> None: ...


class RedpandaPublisher:
    """Connects lazily, keeps one producer for the life of the app."""

    def __init__(self) -> None:
        self._client: RedpandaClient | None = None

    async def publish(self, topic: str, message: BaseModel, key: str) -> None:
        if self._client is None:
            self._client = RedpandaClient()
            await self._client.connect()
        await self._client.send_message(topic, message.model_dump_json(), key=key)

    async def close(self) -> None:
        if self._client is not None:
            await self._client.disconnect()
            self._client = None

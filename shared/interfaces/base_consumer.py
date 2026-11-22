from abc import ABC, abstractmethod
from typing import TypeVar

from shared.utils.redpanda import Message

T = TypeVar("T")


class BaseConsumer(ABC):
    @abstractmethod
    async def connect(self) -> None:
        """Connect to the message broker."""
        ...

    @abstractmethod
    async def disconnect(self) -> None:
        """Disconnect from the message broker."""
        ...

    @abstractmethod
    async def subscribe(self, topics: list[str], group_id: str | None = None) -> None:
        """Subscribe to topics for consumption."""
        ...

    @abstractmethod
    async def poll_messages(self, timeout_ms: int = 1000) -> list[Message]:
        """Poll for new messages from subscribed topics."""
        ...

    @abstractmethod
    async def commit_offsets(self) -> None:
        """Commit current consumer offsets."""
        ...

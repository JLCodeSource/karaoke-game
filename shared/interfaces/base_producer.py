from abc import ABC, abstractmethod
from typing import Generic, TypeVar

from pydantic import BaseModel

E = TypeVar("E", bound=BaseModel)


class BaseProducer(ABC, Generic[E]):
    """Sends one kind of event (E) to a topic."""

    @abstractmethod
    async def send(self, topic: str | None = None, event: E | None = None, key: str | None = None) -> bool:
        """Send an event to the given topic asynchronously."""
        ...

    @abstractmethod
    async def connect(self) -> None:
        """Connect to the message broker."""
        ...

    @abstractmethod
    async def disconnect(self) -> None:
        """Disconnect from the message broker."""
        ...

    @abstractmethod
    async def create_topic(self, topic: str, partitions: int = 1, replication_factor: int = 1) -> bool:
        """Create a new topic."""
        ...

    @abstractmethod
    async def delete_topic(self, topic: str) -> bool:
        """Delete a topic."""
        ...

    @abstractmethod
    async def topic_exists(self, topic: str) -> bool:
        """Check if a topic exists."""
        ...

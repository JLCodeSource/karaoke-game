"""
Notes event producer for the karaoke system.

This module provides an event producer for Notes melody extraction events,
sending MelodyEvent objects to Redpanda/Kafka topics.
"""

from shared.interfaces.base_producer import BaseProducer
from shared.schemas.melody_event import MelodyEvent
from shared.utils.logger import logger
from shared.utils.redpanda import RedpandaClient, RedpandaClientError


class NotesEventProducer(BaseProducer[MelodyEvent]):
    """
    Notes event producer that sends melody events to Redpanda/Kafka.

    This producer handles melody extraction events and sends them to the appropriate topics.
    """

    def __init__(self, client: RedpandaClient | None = None, topic: str | None = None) -> None:
        """
        Initialize the Notes event producer.

        Args:
            client: Redpanda client instance (auto-created if None)
            topic: Default topic for events
        """
        self.client = client or RedpandaClient()
        self.topic = topic

    async def connect(self) -> None:
        """Connect to Redpanda cluster."""
        await self.client.connect()

    async def disconnect(self) -> None:
        """Disconnect from Redpanda cluster."""
        await self.client.disconnect()

    async def send(self, topic: str | None = None, event: MelodyEvent | None = None, key: str | None = None) -> bool:
        """
        Send a Melody event to the specified topic.

        Args:
            topic: Target topic (uses default topic if None)
            event: Melody event to send
            key: Optional key for partitioning

        Returns:
            True if event sent successfully
        """
        if event is None:
            logger.warning("No event provided to send")
            return False

        target_topic = topic or self.topic
        if not target_topic:
            logger.error("No topic specified and no default topic set")
            return False

        try:
            # Convert event to JSON string for RedpandaClient
            message = event.model_dump_json()
            # Send the event using the Redpanda client
            await self.client.send_message(target_topic, message, key if key is not None else event.song_id)
            logger.info(
                "Successfully sent Melody event to topic %s - song_id: %s, user_id: %s, midi_minio_key: %s, "
                "json_minio_key: %s, status: %s, timestamp: %s, error: %s, request_id: %s, version: %s",
                target_topic,
                event.song_id,
                event.user_id,
                event.midi_minio_key,
                event.json_minio_key,
                event.status,
                event.timestamp,
                event.error,
                event.request_id,
                event.version,
            )
        except RedpandaClientError:
            logger.exception("Failed to send Melody event to topic %s", target_topic)
            return False
        logger.debug("Successfully sent Melody event to topic %s: %s", target_topic, message)
        return True

    async def create_topic(self, topic: str, partitions: int = 1, replication_factor: int = 1) -> bool:
        """Create a new topic."""
        return await self.client.create_topic(topic, partitions, replication_factor)

    async def delete_topic(self, topic: str) -> bool:
        """Delete a topic."""
        return await self.client.delete_topic(topic)

    async def topic_exists(self, topic: str) -> bool:
        """Check if a topic exists."""
        return await self.client.topic_exists(topic)

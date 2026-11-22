from shared.interfaces.base_producer import BaseProducer
from shared.schemas.audio_command import AudioProcessingCommand
from shared.schemas.separated_event import SeparatedEvent
from shared.utils.logger import logger
from shared.utils.redpanda import RedpandaClient, RedpandaClientError


class SeparationEventProducer(BaseProducer[SeparatedEvent | AudioProcessingCommand]):
    """
    Separation event producer that sends events to Redpanda/Kafka.

    This producer handles separated audio events and sends them to the appropriate topics.
    """

    def __init__(self, client: RedpandaClient | None = None, topic: str | None = None) -> None:
        """
        Initialize the Separation event producer.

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

    async def send(
        self, topic: str | None = None, event: SeparatedEvent | AudioProcessingCommand | None = None, key: str | None = None
    ) -> bool:
        """
        Send a Separated event to the specified topic.

        Args:
            topic: Target topic (uses default topic if None)
            event: Separated event to send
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
            await self.client.send_message(topic=target_topic, message=message, key=key if key is not None else event.song_id)
        except RedpandaClientError:
            logger.exception("Failed to send Separated event to topic %s", target_topic)
            return False
        logger.info("Successfully sent Separated event to topic %s: %s", target_topic, message)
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

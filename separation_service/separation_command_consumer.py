from shared.interfaces.base_consumer import BaseConsumer
from shared.schemas.audio_command import AudioProcessingCommand
from shared.utils.logger import logger
from shared.utils.redpanda import Message, RedpandaClient, command_from_message


class SeparationCommandConsumer(BaseConsumer):
    def __init__(self, client: RedpandaClient, topic: str, group_id: str | None = None) -> None:
        self.client = client
        self.topic = topic
        self.group_id = group_id or f"separation-command-consumer-{topic}"
        self.consumer: BaseConsumer | None = None
        logger.info("Initialized SeparationCommandConsumer for topic=%s, group_id=%s", topic, self.group_id)

    async def connect(self) -> None:
        """Connect to the message broker."""
        if not await self.client.is_connected():
            await self.client.connect()
        logger.info("SeparationCommandConsumer connected")

    async def disconnect(self) -> None:
        """Disconnect from the message broker."""
        if await self.client.is_connected():
            await self.client.disconnect()
        logger.info("SeparationCommandConsumer disconnected")

    async def subscribe(self, topics: list[str], group_id: str | None = None) -> None:
        """Subscribe to topics for consumption."""
        # Use provided topics and group_id, or fall back to instance values
        actual_topics = topics if topics else [self.topic]
        actual_group_id = group_id or self.group_id
        await self.client.subscribe(actual_topics, actual_group_id)
        logger.info("Subscribed to topics: %s with group: %s", actual_topics, actual_group_id)

    async def poll_messages(self, timeout_ms: int = 1000) -> list[Message]:
        """Poll for new messages from subscribed topics."""
        return await self.client.poll_messages(timeout_ms=timeout_ms)

    async def poll_commands(self, timeout_ms: int = 1000) -> list[AudioProcessingCommand]:
        """Poll for new separation commands."""
        messages = await self.client.poll_messages(timeout_ms=timeout_ms)

        commands = [command for message in messages if (command := command_from_message(message)) is not None]
        if commands:
            logger.info("Polled %s commands from topic %s", len(commands), self.topic)

        return commands

    async def commit_offsets(self) -> None:
        """Commit current consumer offsets."""
        await self.client.commit_offsets()
        logger.debug("Command consumer offsets committed")

"""
Notes command consumer for the karaoke system.

This module provides a consumer for EXTRACT_MELODY commands,
listening to the command topic and parsing incoming commands.
"""

from shared.interfaces.base_consumer import BaseConsumer
from shared.schemas.audio_command import AudioProcessingCommand, AudioProcessingCommandType
from shared.utils.logger import logger
from shared.utils.redpanda import Message, RedpandaClient, command_from_message


def melody_command_from(message: Message) -> AudioProcessingCommand | None:
    """The EXTRACT_MELODY command a message carries; None for any other command or for no valid command."""
    command = command_from_message(message)
    if command is None or command.command != AudioProcessingCommandType.EXTRACT_MELODY:
        if command is not None:
            logger.debug("Ignored non-EXTRACT_MELODY command: %s", command.command.value)
        return None
    return command


class NotesCommandConsumer(BaseConsumer):
    """
    Consumer for Notes EXTRACT_MELODY commands.

    Listens to the command topic and parses incoming EXTRACT_MELODY commands
    for processing by the Notes service.
    """

    def __init__(self, client: RedpandaClient, topic: str, group_id: str | None = None) -> None:
        """
        Initialize the Notes command consumer.

        Args:
            client: Redpanda client instance
            topic: Topic to consume commands from
            group_id: Consumer group ID (auto-generated if not provided)
        """
        self.client = client
        self.topic = topic
        self.group_id = group_id or f"notes-command-consumer-{topic}"
        self.consumer: BaseConsumer | None = None
        logger.info("Initialized NotesCommandConsumer for topic=%s, group_id=%s", topic, self.group_id)

    async def connect(self) -> None:
        """Connect to the message broker."""
        if not await self.client.is_connected():
            await self.client.connect()
        logger.info("NotesCommandConsumer connected")

    async def disconnect(self) -> None:
        """Disconnect from the message broker."""
        if await self.client.is_connected():
            await self.client.disconnect()
        logger.info("NotesCommandConsumer disconnected")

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
        """
        Poll for new Notes EXTRACT_MELODY commands.

        Returns only EXTRACT_MELODY commands, filtering out other command types.
        """
        messages = await self.client.poll_messages(timeout_ms=timeout_ms)

        commands = [command for message in messages if (command := melody_command_from(message)) is not None]
        if commands:
            logger.info("Polled %s EXTRACT_MELODY commands from topic %s", len(commands), self.topic)

        return commands

    async def commit_offsets(self) -> None:
        """Commit current consumer offsets."""
        await self.client.commit_offsets()
        logger.debug("Notes command consumer offsets committed")

"""
BasicPitch command consumer for the karaoke system.

This module provides a consumer for EXTRACT_MELODY commands,
listening to the command topic and parsing incoming commands.
"""

import json
from typing import Any

from shared.interfaces.base_consumer import BaseConsumer
from shared.schemas.audio_command import AudioProcessingCommand
from shared.utils.logger import logger
from shared.utils.redpanda import RedpandaClient


class BasicPitchCommandConsumer(BaseConsumer):
    """
    Consumer for BasicPitch EXTRACT_MELODY commands.

    Listens to the command topic and parses incoming EXTRACT_MELODY commands
    for processing by the BasicPitch service.
    """

    def __init__(self, client: RedpandaClient, topic: str, group_id: str | None = None) -> None:
        """
        Initialize the BasicPitch command consumer.

        Args:
            client: Redpanda client instance
            topic: Topic to consume commands from
            group_id: Consumer group ID (auto-generated if not provided)
        """
        self.client = client
        self.topic = topic
        self.group_id = group_id or f"basicpitch-command-consumer-{topic}"
        self.consumer: BaseConsumer | None = None
        logger.info(f"Initialized BasicPitchCommandConsumer for topic={topic}, group_id={self.group_id}")

    async def connect(self) -> None:
        """Connect to the message broker."""
        if not await self.client.is_connected():
            await self.client.connect()
        logger.info("BasicPitchCommandConsumer connected")

    async def disconnect(self) -> None:
        """Disconnect from the message broker."""
        if await self.client.is_connected():
            await self.client.disconnect()
        logger.info("BasicPitchCommandConsumer disconnected")

    async def subscribe(self, topics: list[str], group_id: str | None = None) -> None:
        """Subscribe to topics for consumption."""
        # Use provided topics and group_id, or fall back to instance values
        actual_topics = topics if topics else [self.topic]
        actual_group_id = group_id or self.group_id
        await self.client.subscribe(actual_topics, actual_group_id)
        logger.info(f"Subscribed to topics: {actual_topics} with group: {actual_group_id}")

    async def poll_messages(self, timeout_ms: int = 1000) -> list[dict[str, Any]]:
        """Poll for new messages from subscribed topics."""
        return await self.client.poll_messages(timeout_ms=timeout_ms)

    async def poll_commands(self, timeout_ms: int = 1000) -> list[AudioProcessingCommand]:
        """
        Poll for new BasicPitch EXTRACT_MELODY commands.

        Returns only EXTRACT_MELODY commands, filtering out other command types.
        """
        messages = await self.client.poll_messages(timeout_ms=timeout_ms)

        commands = []
        for message in messages:
            try:
                # Parse the message content
                if isinstance(message.get("value"), dict) and "content" in message["value"]:
                    content = message["value"]["content"]
                    command_data = json.loads(content) if isinstance(content, str) else content

                    # Create AudioProcessingCommand from the data
                    command = AudioProcessingCommand(**command_data)

                    # Only process EXTRACT_MELODY commands
                    if command.command.value == "extract_melody":
                        commands.append(command)
                        logger.debug(f"Parsed EXTRACT_MELODY command: song_id={command.song_id}")
                    else:
                        logger.debug(f"Ignored non-EXTRACT_MELODY command: {command.command.value}")

            except Exception as e:
                logger.error(f"Failed to parse command message: {e}")
                continue

        if commands:
            logger.info(f"Polled {len(commands)} EXTRACT_MELODY commands from topic {self.topic}")

        return commands

    async def commit_offsets(self) -> None:
        """Commit current consumer offsets."""
        await self.client.commit_offsets()
        logger.debug("BasicPitch command consumer offsets committed")

    def _parse_command_from_message(self, message: dict[str, Any]) -> AudioProcessingCommand | None:
        """
        Parse an AudioProcessingCommand from a message.

        Returns only EXTRACT_MELODY commands, None for other types.
        """
        try:
            # Parse the message content
            if isinstance(message.get("value"), dict) and "content" in message["value"]:
                content = message["value"]["content"]
                command_data = json.loads(content) if isinstance(content, str) else content

                # Create AudioProcessingCommand from the data
                command = AudioProcessingCommand(**command_data)

                # Only return EXTRACT_MELODY commands
                if command.command.value == "extract_melody":
                    logger.debug(f"Parsed EXTRACT_MELODY command: song_id={command.song_id}")
                    return command
                logger.debug(f"Ignored non-EXTRACT_MELODY command: {command.command.value}")

        except Exception as e:
            logger.error(f"Failed to parse command message: {e}")

        return None

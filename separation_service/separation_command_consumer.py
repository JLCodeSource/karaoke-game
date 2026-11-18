import json
from typing import Any

from shared.interfaces.base_consumer import BaseConsumer
from shared.schemas.audio_command import AudioProcessingCommand
from shared.utils.logger import logger
from shared.utils.redpanda import RedpandaClient


class SeparationCommandConsumer(BaseConsumer):
    def __init__(self, client: RedpandaClient, topic: str, group_id: str | None = None) -> None:
        self.client = client
        self.topic = topic
        self.group_id = group_id or f"separation-command-consumer-{topic}"
        self.consumer: BaseConsumer | None = None
        logger.info(f"Initialized SeparationCommandConsumer for topic={topic}, group_id={self.group_id}")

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
        logger.info(f"Subscribed to topics: {actual_topics} with group: {actual_group_id}")

    async def poll_messages(self, timeout_ms: int = 1000) -> list[dict[str, Any]]:
        """Poll for new messages from subscribed topics."""
        return await self.client.poll_messages(timeout_ms=timeout_ms)

    async def poll_commands(self, timeout_ms: int = 1000) -> list[AudioProcessingCommand]:
        """Poll for new separation commands."""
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
                    commands.append(command)
                    logger.debug(f"Parsed command: {command.command} for song_id={command.song_id}")

            except Exception as e:
                logger.error(f"Failed to parse command message: {e}")
                continue

        if commands:
            logger.info(f"Polled {len(commands)} commands from topic {self.topic}")

        return commands

    async def commit_offsets(self) -> None:
        """Commit current consumer offsets."""
        await self.client.commit_offsets()
        logger.debug("Command consumer offsets committed")

    def _parse_command_from_message(self, message: dict[str, Any]) -> AudioProcessingCommand | None:
        """Parse a AudioProcessingCommand from a message."""
        try:
            # Parse the message content
            if isinstance(message.get("value"), dict) and "content" in message["value"]:
                content = message["value"]["content"]
                command_data = json.loads(content) if isinstance(content, str) else content

                # Create AudioProcessingCommand from the data
                command = AudioProcessingCommand(**command_data)
                logger.debug(f"Parsed command: {command.command} for song_id={command.song_id}")
                return command

        except Exception as e:
            logger.error(f"Failed to parse command message: {e}")

        return None

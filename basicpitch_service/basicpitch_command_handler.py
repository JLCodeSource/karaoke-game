"""
BasicPitch command handler for the karaoke system.

This module provides a handler for EXTRACT_MELODY commands,
processing vocal audio files and extracting melody notes.
"""

import asyncio
import json
from typing import Any

from basicpitch_melody_extractor import BasicPitchMelodyExtractor
from shared.interfaces.base_consumer import BaseConsumer
from shared.interfaces.base_producer import BaseProducer
from shared.schemas.audio_command import AudioProcessingCommand, AudioProcessingCommandType
from shared.schemas.melody_event import MelodyEvent, MelodyEventStatus
from shared.utils.logger import logger
from shared.utils.minio import MinioClient


class BasicPitchCommandHandler:
    """
    Handler for BasicPitch EXTRACT_MELODY commands.

    Processes EXTRACT_MELODY commands by extracting melody notes from vocal audio
    and emitting appropriate events.
    """

    def __init__(
        self,
        producer: BaseProducer,
        consumer: BaseConsumer,
        melody_bucket: str,
        vocal_bucket: str = "karaoke-vocals",
        event_topic: str = "melody-events",
        command_topic: str = "audio-commands",
        max_concurrent: int = 3,
        minio_client: MinioClient | None = None,
    ) -> None:
        """
        Initialize the BasicPitch command handler.

        Args:
            producer: Event producer for emitting melody events
            consumer: Command consumer for receiving EXTRACT_MELODY commands
            melody_bucket: MinIO bucket for storing melody files
            vocal_bucket: MinIO bucket containing vocal audio files
            event_topic: Topic for emitting melody events
            command_topic: Topic for receiving commands
            max_concurrent: Maximum concurrent melody extractions
        """
        self.producer = producer
        self.consumer = consumer
        self.melody_bucket = melody_bucket
        self.vocal_bucket = vocal_bucket
        self.event_topic = event_topic
        self.command_topic = command_topic
        self.max_concurrent = max_concurrent
        self.minio_client = minio_client if minio_client else None

        # Initialize the melody extractor
        self.extractor = BasicPitchMelodyExtractor(
            melody_bucket=melody_bucket,
            minio_client=self.minio_client,
        )

        logger.info(
            f"Initialized BasicPitchCommandHandler with event_topic={event_topic}, "
            f"command_topic={command_topic}, melody_bucket={melody_bucket}, "
            f"vocal_bucket={vocal_bucket}, max_concurrent={max_concurrent}"
        )
        self._semaphore = asyncio.Semaphore(self.max_concurrent)

    def _create_event(
        self,
        song_id: str,
        user_id: str | None,
        status: MelodyEventStatus,
        request_id: str | None,
        version: str,
        error: str | None = None,
        midi_minio_key: str | None = None,
        json_minio_key: str | None = None,
        melody: list[dict[str, float | int]] | None = None,
    ) -> MelodyEvent:
        """Create a MelodyEvent with common parameters."""
        return MelodyEvent(
            song_id=song_id,
            user_id=user_id,
            status=status,
            request_id=request_id,
            version=version,
            error=error,
            midi_minio_key=midi_minio_key,
            json_minio_key=json_minio_key,
            melody=melody,
        )

    async def _emit_message(self, topic: str, message: MelodyEvent | AudioProcessingCommand) -> None:
        """Emit a message to a topic if producer is available."""
        if self.producer:
            logger.debug(f"Emitting {type(message).__name__} to {topic}: {message}")
            await self.producer.send(topic, message)

    async def handle(self, command: AudioProcessingCommand) -> None:
        """
        Handle an EXTRACT_MELODY command.

        Args:
            command: The EXTRACT_MELODY command to process
        """
        logger.info(
            f"Handling EXTRACT_MELODY command: song_id={command.song_id}, "
            f"user_id={command.user_id}, request_id={command.request_id}"
        )

        # Only handle EXTRACT_MELODY commands
        if command.command != AudioProcessingCommandType.EXTRACT_MELODY:
            logger.info(
                f"Received non-EXTRACT_MELODY command {command.command} "
                f"for request_id={command.request_id} - skipping processing"
            )
            return

        # Emit PENDING event
        pending_event = self._create_event(
            song_id=command.song_id,
            user_id=command.user_id,
            status=MelodyEventStatus.PENDING,
            request_id=command.request_id,
            version=command.version,
        )
        await self._emit_message(self.event_topic, pending_event)

        async with self._semaphore:
            logger.debug(f"Acquired semaphore for command: {command.request_id}")
            await self._process_command(command)

    async def consume_and_process_commands(self) -> None:
        """Consume EXTRACT_MELODY commands from the command topic and process them."""
        if not self.consumer:
            logger.warning("No consumer configured, cannot consume commands")
            return

        logger.info(f"Starting to consume EXTRACT_MELODY commands from topic: {self.command_topic}")

        # Subscribe to the command topic
        await self.consumer.subscribe([self.command_topic])

        background_tasks = set()

        while True:
            try:
                # Poll for messages and filter for EXTRACT_MELODY commands
                messages = await self.consumer.poll_messages()

                # Parse and filter commands
                for message in messages:
                    command = self._parse_command_from_message(message)
                    if command and command.command == AudioProcessingCommandType.EXTRACT_MELODY:
                        logger.info(
                            f"Received EXTRACT_MELODY command: song_id={command.song_id}, "
                            f"user_id={command.user_id}, request_id={command.request_id}"
                        )
                        # Process command asynchronously and store reference
                        task = asyncio.create_task(self.handle(command))
                        background_tasks.add(task)
                        logger.debug(f"Created background task for request_id={command.request_id}")
                        task.add_done_callback(background_tasks.discard)

                # Commit offsets
                await self.consumer.commit_offsets()

                # Small delay to prevent busy waiting
                await asyncio.sleep(0.1)

            except Exception as e:
                logger.error(f"Error consuming EXTRACT_MELODY commands: {e}")
                await asyncio.sleep(1)  # Wait before retrying

    def _parse_command_from_message(self, message: dict[str, Any]) -> AudioProcessingCommand | None:
        """Parse an AudioProcessingCommand from a message."""
        try:
            # Parse the message content
            if isinstance(message.get("value"), dict) and "content" in message["value"]:
                content = message["value"]["content"]
                command_data = json.loads(content) if isinstance(content, str) else content

                # Create AudioProcessingCommand from the data
                command = AudioProcessingCommand(**command_data)

                # Only return EXTRACT_MELODY commands
                if command.command == AudioProcessingCommandType.EXTRACT_MELODY:
                    logger.debug(f"Parsed EXTRACT_MELODY command: song_id={command.song_id}")
                    return command

        except Exception as e:
            logger.error(f"Failed to parse command message: {e}")

        return None

    async def _check_melody_files_exist(self, song_id: str) -> bool:
        """
        Check if melody files already exist for a song.

        Args:
            song_id: Unique identifier for the song

        Returns:
            True if both MIDI and JSON files exist
        """
        return await self.extractor.check_melody_files_exist(song_id, self.melody_bucket)

    async def _process_command(self, command: AudioProcessingCommand) -> None:
        """
        Process an EXTRACT_MELODY command.

        Args:
            command: The EXTRACT_MELODY command to process
        """
        logger.info(f"Processing EXTRACT_MELODY command: request_id={command.request_id}")

        # Emit PROCESSING event
        processing_event = self._create_event(
            song_id=command.song_id,
            user_id=command.user_id,
            status=MelodyEventStatus.PROCESSING,
            request_id=command.request_id,
            version=command.version,
        )
        await self._emit_message(self.event_topic, processing_event)

        try:
            # Check if melody files already exist
            files_exist = await self._check_melody_files_exist(command.song_id)

            if files_exist:
                logger.info(f"Melody files already exist for song_id={command.song_id}, skipping processing")
                # Emit complete event without processing
                complete_event = self._create_event(
                    song_id=command.song_id,
                    user_id=command.user_id,
                    status=MelodyEventStatus.COMPLETE,
                    request_id=command.request_id,
                    version=command.version,
                )
                await self._emit_message(self.event_topic, complete_event)
                return

            # Construct vocal audio path - use provided path or default
            audio_path_param = command.params.get("audio_path") if command.params else None
            if isinstance(audio_path_param, str):
                vocals_path = audio_path_param
                logger.debug(f"Using provided vocals path: {vocals_path}")
            else:
                vocals_path = f"minio://{self.vocal_bucket}/{command.song_id}_vocals.mp3"
                logger.debug(f"Constructed vocals path: {vocals_path}")

            # Extract melody
            result = await self.extractor.extract_melody(
                song_id=command.song_id,
                vocals_path=vocals_path,
                output_bucket=self.melody_bucket,
            )

            # Emit complete event with file information
            melody_value = result.get("melody")
            melody = melody_value if isinstance(melody_value, list) else None
            complete_event = self._create_event(
                song_id=command.song_id,
                user_id=command.user_id,
                status=MelodyEventStatus.COMPLETE,
                request_id=command.request_id,
                version=command.version,
                midi_minio_key=str(result.get("midi_file")) if result.get("midi_file") else None,
                json_minio_key=str(result.get("json_file")) if result.get("json_file") else None,
                melody=melody,
            )
            await self._emit_message(self.event_topic, complete_event)

            logger.info(f"Successfully completed melody extraction for {command.song_id}: {result}")

        except Exception as e:
            logger.error(f"Error processing EXTRACT_MELODY command {command.request_id}: {e}")
            error_event = self._create_event(
                song_id=command.song_id,
                user_id=command.user_id,
                status=MelodyEventStatus.ERROR,
                request_id=command.request_id,
                version=command.version,
                error=str(e),
            )
            await self._emit_message(self.event_topic, error_event)

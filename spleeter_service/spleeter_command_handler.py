import asyncio
import json
from typing import Any

from shared.config import AUDIO_COMMANDS_TOPIC, SEPARATED_EVENTS_TOPIC, SOURCE_BUCKET
from shared.interfaces.base_consumer import BaseConsumer
from shared.interfaces.base_producer import BaseProducer
from shared.schemas.audio_command import AudioProcessingCommand, AudioProcessingCommandType
from shared.schemas.separated_event import SeparatedEvent, SeparatedEventStatus
from shared.utils.logger import logger
from spleeter_separator import SpleeterSeparator


class SpleeterCommandHandler:
    def __init__(
        self,
        producer: BaseProducer,
        consumer: BaseConsumer,
        vocal_bucket: str,
        accompaniment_bucket: str,
        source_bucket: str = SOURCE_BUCKET,
        event_topic: str = SEPARATED_EVENTS_TOPIC,
        command_topic: str = AUDIO_COMMANDS_TOPIC,
        max_concurrent: int = 5,
    ) -> None:
        self.producer = producer
        self.consumer = consumer
        self.source_bucket = source_bucket
        self.event_topic = event_topic
        self.command_topic = command_topic
        self.max_concurrent = max_concurrent
        self.separator = SpleeterSeparator(
            vocal_bucket=vocal_bucket,
            accompaniment_bucket=accompaniment_bucket,
        )
        logger.info(
            f"Initialized SpleeterCommandHandler with event_topic={event_topic}, command_topic={command_topic}, "
            f"audio_bucket={self.source_bucket}, max_concurrent={max_concurrent}"
        )
        self._semaphore = asyncio.Semaphore(self.max_concurrent)

    def _create_event(
        self,
        song_id: str,
        user_id: str | None,
        status: SeparatedEventStatus,
        request_id: str | None,
        version: str,
        error: str | None = None,
    ) -> SeparatedEvent:
        """Create a SeparatedEvent with common parameters."""
        return SeparatedEvent(
            song_id=song_id,
            user_id=user_id,
            status=status,
            request_id=request_id,
            version=version,
            error=error,
        )

    async def _emit_message(self, topic: str, message: SeparatedEvent | AudioProcessingCommand) -> None:
        """Emit a message to a topic if producer is available."""
        if self.producer:
            logger.debug(f"Emitting {type(message).__name__} to {topic}: {message}")
            await self.producer.send(topic, message)

    def _create_extract_melody_command(
        self,
        song_id: str,
        user_id: str | None,
        request_id: str | None,
        version: str,
    ) -> AudioProcessingCommand:
        """Create an EXTRACT_MELODY command."""
        return AudioProcessingCommand(
            song_id=song_id,
            user_id=user_id,
            command=AudioProcessingCommandType.EXTRACT_MELODY,
            params={},  # basicpitch_service will determine audio_path and output_bucket
            request_id=request_id,  # Keep original request_id for traceability
            version=version,
        )

    async def handle(self, command: AudioProcessingCommand) -> None:
        logger.info(
            f"Handling command: {command.command} for song_id={command.song_id}, "
            f"user_id={command.user_id}, request_id={command.request_id}"
        )

        # Handle irrelevant commands (known but not for this service)
        if command.command in (AudioProcessingCommandType.CONVERT, AudioProcessingCommandType.EXTRACT_MELODY):
            logger.info(
                f"Received irrelevant command {command.command} for request_id={command.request_id} - skipping processing"
            )
            return

        # Emit PENDING
        pending_event = self._create_event(
            song_id=command.song_id,
            user_id=command.user_id,
            status=SeparatedEventStatus.PENDING,
            request_id=command.request_id,
            version=command.version,
        )
        await self._emit_message(self.event_topic, pending_event)

        async with self._semaphore:
            logger.debug(f"Acquired semaphore for command: {command.request_id}")
            await self._process_command(command)

    async def consume_and_process_commands(self) -> None:
        """Consume commands from the command topic and process them."""
        if not self.consumer:
            logger.warning("No consumer configured, cannot consume commands")
            return

        logger.info(f"Starting to consume commands from topic: {self.command_topic}")

        # Subscribe to the command topic
        await self.consumer.subscribe([self.command_topic])

        background_tasks: set[asyncio.Task[None]] = set()

        try:
            while True:
                await self._consume_and_process_batch(background_tasks)

        except asyncio.CancelledError:
            logger.info("Command consumption cancelled, cleaning up...")
            await self._cleanup_background_tasks(background_tasks)
            raise  # Re-raise to properly handle cancellation

    async def _consume_and_process_batch(self, background_tasks: set[asyncio.Task[None]]) -> None:
        """Consume and process a single batch of messages."""
        try:
            # Poll for messages
            messages: list[dict[str, Any]] = await self.consumer.poll_messages()

            # Parse and process commands
            for message in messages:
                await self._process_single_message(message, background_tasks)

            # Commit offsets
            await self.consumer.commit_offsets()

            # Small delay to prevent busy waiting
            await asyncio.sleep(0.1)

        except Exception as e:
            logger.error(f"Error consuming commands: {e}")
            await asyncio.sleep(1)  # Wait before retrying

    async def _process_single_message(self, message: dict[str, Any], background_tasks: set[asyncio.Task[None]]) -> None:
        """Process a single message and create background task if valid."""
        try:
            command = self._parse_command_from_message(message)
            if command:
                logger.info(
                    f"Received command: {command.command} for song_id={command.song_id}, "
                    f"user_id={command.user_id}, request_id={command.request_id}"
                )
                # Process command asynchronously and store reference
                task: asyncio.Task[None] = asyncio.create_task(self.handle(command))
                background_tasks.add(task)
                task.add_done_callback(background_tasks.discard)
            else:
                logger.warning(f"Could not parse command from message: {message}")
        except Exception as e:
            logger.error(f"Failed to process message: {e}")

    async def _cleanup_background_tasks(self, background_tasks: set[asyncio.Task[None]]) -> None:
        """Clean up all background tasks with proper timeout handling."""
        if not background_tasks:
            return

        logger.info(f"Cancelling {len(background_tasks)} background tasks")

        # Cancel all pending tasks
        for task in background_tasks:
            if not task.done():
                task.cancel()

        # Wait for all tasks to be cancelled with timeout
        if background_tasks:
            try:
                await asyncio.wait_for(asyncio.gather(*background_tasks, return_exceptions=True), timeout=5.0)
            except (TimeoutError, asyncio.CancelledError):
                logger.warning("Timeout waiting for background tasks to cancel")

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

    async def _check_separated_file_exists(self, song_id: str, part_type: str) -> bool:
        """Check if a separated audio file exists in MinIO."""
        try:
            # Determine the bucket based on part type
            if part_type == "vocals":
                bucket = self.separator.vocal_bucket
            elif part_type == "accompaniment":
                bucket = self.separator.accompaniment_bucket
            else:
                logger.warning(f"Unknown part_type: {part_type}")
                return False

            # Construct object key (same format as used in SpleeterSeparator._upload_separated_part)
            object_key = f"{song_id}_{part_type}.mp3"

            # Check if file exists by trying to get its metadata
            await self.separator.minio_client.get_object_metadata(bucket, object_key)
            logger.debug(f"File exists: minio://{bucket}/{object_key}")
            return True

        except Exception as e:
            # If metadata retrieval fails, assume file doesn't exist
            logger.debug(f"File does not exist or cannot be accessed: {song_id}_{part_type}.mp3 - {e}")
            return False

    async def _process_command(self, command: AudioProcessingCommand) -> None:
        logger.info(f"Processing command: {command.command} for request_id={command.request_id}")

        processing_event = self._create_event(
            song_id=command.song_id,
            user_id=command.user_id,
            status=SeparatedEventStatus.PROCESSING,
            request_id=command.request_id,
            version=command.version,
        )
        await self._emit_message(self.event_topic, processing_event)

        try:
            if command.command == AudioProcessingCommandType.SPLIT:
                logger.info(f"Dispatching to _handle_split for request_id={command.request_id}")
                await self._handle_split(command)
            else:
                logger.warning(f"Unknown command type: {command.command} for request_id={command.request_id}")
                await self._handle_unknown_command(command)
        except Exception as err:
            logger.error(f"Error processing command {command.request_id}: {err}")

    async def _handle_split(self, command: AudioProcessingCommand) -> None:
        logger.info(f"Handling SPLIT for song_id={command.song_id}, request_id={command.request_id}")
        try:
            # "high" is the default; params {"quality": "fast"} asks for the small, quicker model
            requested_quality = (command.params or {}).get("quality")
            quality = str(requested_quality or "high")

            # Check if separated files already exist (an explicit quality="high" request redoes them)
            vocal_exists = await self._check_separated_file_exists(command.song_id, "vocals")
            accompaniment_exists = await self._check_separated_file_exists(command.song_id, "accompaniment")

            if vocal_exists and accompaniment_exists and requested_quality != "high":
                logger.info(f"Separated files already exist for song_id={command.song_id}, skipping processing")
                # Emit complete event without processing
                complete_event = self._create_event(
                    song_id=command.song_id,
                    user_id=command.user_id,
                    status=SeparatedEventStatus.COMPLETE,
                    request_id=command.request_id,
                    version=command.version,
                )
                await self._emit_message(self.event_topic, complete_event)

                # Emit EXTRACT_MELODY command even when files already exist
                # The basicpitch_service will check if it has previously executed and skip if so
                melody_command = self._create_extract_melody_command(
                    song_id=command.song_id,
                    user_id=command.user_id,
                    request_id=command.request_id,
                    version=command.version,
                )
                await self._emit_message(self.command_topic, melody_command)

                return

            # The ingest endpoint names the stored audio in params.source_key (any supported format);
            # without it the song is expected at <source_bucket>/<song_id>.mp3
            source_key = str((command.params or {}).get("source_key") or f"{command.song_id}.mp3")
            audio_path = f"minio://{self.source_bucket}/{source_key}"
            logger.debug(f"Constructed audio path: {audio_path}")

            # Perform audio separation
            separated_parts = await self.separator.separate_audio(command.song_id, audio_path, quality)

            # Emit complete event
            complete_event = self._create_event(
                song_id=command.song_id,
                user_id=command.user_id,
                status=SeparatedEventStatus.COMPLETE,
                request_id=command.request_id,
                version=command.version,
            )
            await self._emit_message(self.event_topic, complete_event)

            # Emit EXTRACT_MELODY command for basicpitch_service
            melody_command = self._create_extract_melody_command(
                song_id=command.song_id,
                user_id=command.user_id,
                request_id=command.request_id,
                version=command.version,
            )
            await self._emit_message(self.command_topic, melody_command)

            logger.info(f"Successfully completed split for {command.song_id}: {separated_parts}")

        except Exception as e:
            logger.error(f"Error in _handle_split for request_id={command.request_id}: {e}")
            error_event = self._create_event(
                song_id=command.song_id,
                user_id=command.user_id,
                status=SeparatedEventStatus.ERROR,
                request_id=command.request_id,
                version=command.version,
                error=str(e),
            )
            await self._emit_message(self.event_topic, error_event)

    async def _handle_unknown_command(self, command: AudioProcessingCommand) -> None:
        logger.warning(
            f"Handling unknown command type: {command.command} for song_id={command.song_id}, request_id={command.request_id}"
        )
        error_event = self._create_event(
            song_id=command.song_id,
            user_id=command.user_id,
            status=SeparatedEventStatus.ERROR,
            request_id=command.request_id,
            version=command.version,
            error=f"Unknown command: {command.command}",
        )
        await self._emit_message(self.event_topic, error_event)

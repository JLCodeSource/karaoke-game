import asyncio

from shared.config import AUDIO_COMMANDS_TOPIC, SEPARATED_EVENTS_TOPIC, SOURCE_BUCKET
from shared.interfaces.base_consumer import BaseConsumer
from shared.interfaces.base_producer import BaseProducer
from shared.schemas.audio_command import AudioProcessingCommand, AudioProcessingCommandType
from shared.schemas.separated_event import SeparatedEvent, SeparatedEventStatus
from shared.separation_options import DEFAULT_OPTION, stem_key
from shared.utils.logger import logger
from shared.utils.redpanda import Message, command_from_message
from stem_separator import StemSeparator


def _run_of(command: AudioProcessingCommand) -> tuple[str, bool]:
    """The option a split runs ("high" unless params name one) and whether it is a later run of the song."""
    params = command.params or {}
    return str(params.get("quality") or DEFAULT_OPTION), bool(params.get("later"))


class SeparationCommandHandler:
    def __init__(
        self,
        producer: BaseProducer[SeparatedEvent | AudioProcessingCommand],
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
        self.separator = StemSeparator(
            vocal_bucket=vocal_bucket,
            accompaniment_bucket=accompaniment_bucket,
        )
        logger.info(
            "Initialized SeparationCommandHandler with event_topic=%s, command_topic=%s, audio_bucket=%s, max_concurrent=%s",
            event_topic,
            command_topic,
            self.source_bucket,
            max_concurrent,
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
        command: AudioProcessingCommand | None = None,
    ) -> SeparatedEvent:
        """Create a SeparatedEvent with common parameters, naming the option and run of a split ``command``."""
        option, later = _run_of(command) if command is not None else (None, False)
        return SeparatedEvent(
            song_id=song_id,
            user_id=user_id,
            status=status,
            request_id=request_id,
            version=version,
            error=error,
            option=option,
            later=later,
        )

    async def _emit_message(self, topic: str, message: SeparatedEvent | AudioProcessingCommand) -> None:
        """Emit a message to a topic if producer is available."""
        if self.producer:
            logger.debug("Emitting %s to %s", type(message).__name__, topic)
            await self.producer.send(topic, message)

    def _create_extract_melody_command(
        self,
        song_id: str,
        user_id: str | None,
        request_id: str | None,
        version: str,
        option: str,
    ) -> AudioProcessingCommand:
        """Create an EXTRACT_MELODY command for the vocals of the separation option that was run."""
        return AudioProcessingCommand(
            song_id=song_id,
            user_id=user_id,
            command=AudioProcessingCommandType.EXTRACT_MELODY,
            params={"audio_path": f"minio://{self.separator.vocal_bucket}/{stem_key(song_id, option, 'vocals')}"},
            request_id=request_id,  # Keep original request_id for traceability
            version=version,
        )

    async def handle(self, command: AudioProcessingCommand) -> None:
        logger.info(
            "Handling command: %s for song_id=%s, user_id=%s, request_id=%s",
            command.command,
            command.song_id,
            command.user_id,
            command.request_id,
        )

        # Handle irrelevant commands (known but not for this service)
        if command.command in (AudioProcessingCommandType.CONVERT, AudioProcessingCommandType.EXTRACT_MELODY):
            logger.info(
                "Received irrelevant command %s for request_id=%s - skipping processing", command.command, command.request_id
            )
            return

        # Emit PENDING
        pending_event = self._create_event(
            song_id=command.song_id,
            user_id=command.user_id,
            status=SeparatedEventStatus.PENDING,
            request_id=command.request_id,
            version=command.version,
            command=command,
        )
        await self._emit_message(self.event_topic, pending_event)

        async with self._semaphore:
            logger.debug("Acquired semaphore for command: %s", command.request_id)
            await self.process_command(command)

    async def consume_and_process_commands(self) -> None:
        """Consume commands from the command topic and process them."""
        if not self.consumer:
            logger.warning("No consumer configured, cannot consume commands")
            return

        logger.info("Starting to consume commands from topic: %s", self.command_topic)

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
            messages = await self.consumer.poll_messages()

            # Parse and process commands
            for message in messages:
                await self._process_single_message(message, background_tasks)

            # Commit offsets
            await self.consumer.commit_offsets()

            # Small delay to prevent busy waiting
            await asyncio.sleep(0.1)

        except Exception:
            logger.exception("Error consuming commands")
            await asyncio.sleep(1)  # Wait before retrying

    async def _process_single_message(self, message: Message, background_tasks: set[asyncio.Task[None]]) -> None:
        """Process a single message and create background task if valid."""
        try:
            command = command_from_message(message)
            if command:
                logger.info(
                    "Received command: %s for song_id=%s, user_id=%s, request_id=%s",
                    command.command,
                    command.song_id,
                    command.user_id,
                    command.request_id,
                )
                # Process command asynchronously and store reference
                task: asyncio.Task[None] = asyncio.create_task(self.handle(command))
                background_tasks.add(task)
                task.add_done_callback(background_tasks.discard)
            else:
                logger.warning("Could not parse a command from a message on %s", message["topic"])
        except Exception:
            logger.exception("Failed to process message")

    async def _cleanup_background_tasks(self, background_tasks: set[asyncio.Task[None]]) -> None:
        """Clean up all background tasks with proper timeout handling."""
        if not background_tasks:
            return

        logger.info("Cancelling %s background tasks", len(background_tasks))

        # Cancel all pending tasks
        for task in background_tasks:
            if not task.done():
                task.cancel()

        # Wait for all tasks to be cancelled with timeout
        try:
            await asyncio.wait_for(asyncio.gather(*background_tasks, return_exceptions=True), timeout=5.0)
        except (TimeoutError, asyncio.CancelledError):
            logger.warning("Timeout waiting for background tasks to cancel")

    async def check_separated_file_exists(self, song_id: str, part_type: str, option: str | None = None) -> bool:
        """Check if a separated audio file exists in MinIO (an option's stems have the option in their key)."""
        if part_type == "vocals":
            bucket = self.separator.vocal_bucket
        elif part_type == "accompaniment":
            bucket = self.separator.accompaniment_bucket
        else:
            logger.warning("Unknown part_type: %s", part_type)
            return False
        # Same key format as StemSeparator.upload_separated_part
        return await self.separator.minio_client.object_exists(bucket, stem_key(song_id, option, part_type))

    async def process_command(self, command: AudioProcessingCommand) -> None:
        logger.info("Processing command: %s for request_id=%s", command.command, command.request_id)

        processing_event = self._create_event(
            song_id=command.song_id,
            user_id=command.user_id,
            status=SeparatedEventStatus.PROCESSING,
            request_id=command.request_id,
            version=command.version,
            command=command,
        )
        await self._emit_message(self.event_topic, processing_event)

        try:
            if command.command == AudioProcessingCommandType.SPLIT:
                logger.info("Dispatching to handle_split for request_id=%s", command.request_id)
                await self.handle_split(command)
            else:
                logger.warning("Unknown command type: %s for request_id=%s", command.command, command.request_id)
                await self._handle_unknown_command(command)
        except Exception:
            logger.exception("Error processing command %s", command.request_id)

    async def handle_split(self, command: AudioProcessingCommand) -> None:
        logger.info("Handling SPLIT for song_id=%s, request_id=%s", command.song_id, command.request_id)
        try:
            # "high" is the default; params {"quality": "fast"} asks for the small, quicker model
            quality, later = _run_of(command)

            # Check if this option's stems already exist (the game server removes them first to have them redone)
            vocal_exists = await self.check_separated_file_exists(command.song_id, "vocals", quality)
            accompaniment_exists = await self.check_separated_file_exists(command.song_id, "accompaniment", quality)

            if vocal_exists and accompaniment_exists:
                logger.info("Separated files already exist for song_id=%s, skipping processing", command.song_id)
                # Emit complete event without processing
                complete_event = self._create_event(
                    song_id=command.song_id,
                    user_id=command.user_id,
                    status=SeparatedEventStatus.COMPLETE,
                    request_id=command.request_id,
                    version=command.version,
                    command=command,
                )
                await self._emit_message(self.event_topic, complete_event)

                # Emit EXTRACT_MELODY command even when files already exist
                # The notes_service will check if it has previously executed and skip if so
                melody_command = self._create_extract_melody_command(
                    song_id=command.song_id,
                    user_id=command.user_id,
                    request_id=command.request_id,
                    version=command.version,
                    option=quality,
                )
                if not later:  # a later run's vocals are not the active option's: the first run made the notes
                    await self._emit_message(self.command_topic, melody_command)

                return

            # The ingest endpoint names the stored audio in params.source_key (any supported format);
            # without it the song is expected at <source_bucket>/<song_id>.mp3
            source_key = str((command.params or {}).get("source_key") or f"{command.song_id}.mp3")
            audio_path = f"minio://{self.source_bucket}/{source_key}"

            # Perform audio separation
            separated_parts = await self.separator.separate_audio(command.song_id, audio_path, quality)

            # Emit complete event
            complete_event = self._create_event(
                song_id=command.song_id,
                user_id=command.user_id,
                status=SeparatedEventStatus.COMPLETE,
                request_id=command.request_id,
                version=command.version,
                command=command,
            )
            await self._emit_message(self.event_topic, complete_event)

            # Emit EXTRACT_MELODY command for notes_service
            melody_command = self._create_extract_melody_command(
                song_id=command.song_id,
                user_id=command.user_id,
                request_id=command.request_id,
                version=command.version,
                option=quality,
            )
            if not later:
                await self._emit_message(self.command_topic, melody_command)

            logger.info("Completed split for %s (%d parts)", command.song_id, len(separated_parts))

        except Exception as e:
            logger.exception("Error in handle_split for request_id=%s", command.request_id)
            error_event = self._create_event(
                song_id=command.song_id,
                user_id=command.user_id,
                status=SeparatedEventStatus.ERROR,
                request_id=command.request_id,
                version=command.version,
                error=str(e),
                command=command,
            )
            await self._emit_message(self.event_topic, error_event)

    async def _handle_unknown_command(self, command: AudioProcessingCommand) -> None:
        logger.warning(
            "Handling unknown command type: %s for song_id=%s, request_id=%s",
            command.command,
            command.song_id,
            command.request_id,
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

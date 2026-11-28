#!/usr/bin/env python3
"""
Interactive CLI tool for sending test messages to Redpanda queues.

This tool provides an interactive interface to:
- Select topics with sensible defaults
- Choose from available schemas
- Fill in message fields with defaults
- Send messages to Redpanda
"""

import asyncio
import json
import uuid
from time import time
from typing import Any

try:
    import questionary

    HAS_QUESTIONARY = True
except ImportError:
    HAS_QUESTIONARY = False

import contextlib

from pydantic import BaseModel, ValidationError

from shared.schemas.audio_command import AudioListeningCommand, AudioProcessingCommand
from shared.utils.logger import logger
from shared.utils.redpanda import RedpandaClientError, create_redpanda_client


class RedpandaMessageCLI:
    """Interactive CLI for sending test messages to Redpanda."""

    def __init__(self) -> None:
        self.client = create_redpanda_client()
        self.schemas = self._get_available_command_schemas()
        self.topics = self._get_default_command_topics()

    def _get_available_command_schemas(self) -> dict[str, type[BaseModel]]:
        """Get all available message schemas."""
        return {
            "AudioProcessingCommand": AudioProcessingCommand,
            "AudioListeningCommand": AudioListeningCommand,
        }

    def _get_default_command_topics(self) -> list[str]:
        """Get default topic suggestions."""
        return [
            "audio-commands",
        ]

    def _ask_question(self, question: str, default: str = "", choices: list[str] | None = None) -> str:
        """Ask a question using the best available input method."""
        global HAS_QUESTIONARY

        if HAS_QUESTIONARY and choices:
            try:
                return questionary.select(question, choices=choices).ask()  # type: ignore
            except RuntimeError:
                # Fallback if asyncio event loop issue
                HAS_QUESTIONARY = False
        elif HAS_QUESTIONARY:
            try:
                return questionary.text(question, default=default).ask()  # type: ignore
            except RuntimeError:
                # Fallback if asyncio event loop issue
                HAS_QUESTIONARY = False

        # Fallback to basic input
        if choices:
            print(f"\n{question}")
            for i, choice in enumerate(choices, 1):
                print(f"{i}. {choice}")
            while True:
                try:
                    choice_idx = int(input("Enter choice number: ")) - 1
                    if 0 <= choice_idx < len(choices):
                        return choices[choice_idx]
                    print("Invalid choice. Try again.")
                except ValueError:
                    print("Please enter a valid number.")
        else:
            return input(f"{question} [{default}]: ").strip() or default

    def _ask_yes_no(self, question: str, *, default: bool = True) -> bool:
        """Ask a yes/no question."""
        global HAS_QUESTIONARY

        if HAS_QUESTIONARY:
            try:
                return questionary.confirm(question, default=default).ask()  # type: ignore
            except RuntimeError:
                # Fallback if asyncio event loop issue
                HAS_QUESTIONARY = False

        # Fallback to basic input
        response = input(f"{question} [{'Y/n' if default else 'y/N'}]: ").strip().lower()
        if not response:
            return default
        return response in ("y", "yes", "true", "1")

    async def select_topic(self) -> str:
        """Let user select or enter a topic."""
        print("\n📝 Select Topic")
        print("-" * 30)

        # Add option to enter custom topic
        topic_choices = [*self.topics, "[Enter custom topic]"]

        selected = self._ask_question("Choose a topic:", choices=topic_choices)

        if selected == "[Enter custom topic]":
            return self._ask_question("Enter custom topic name:")

        return selected

    def select_schema(self) -> str:
        """Let user select a schema."""
        print("\n📋 Select Schema")
        print("-" * 30)

        schema_names = list(self.schemas.keys())
        return self._ask_question("Choose a message schema:", choices=schema_names)

    def _get_field_value(self, field_name: str, field_type: object, default_value: object = None) -> object:
        """Get a field value from user input."""
        type_name = getattr(field_type, "__name__", str(field_type))

        # Handle different field types
        if field_name == "command" and "CommandType" in type_name:
            # Handle enum fields
            if "AudioProcessingCommandType" in type_name:
                from shared.schemas.audio_command import AudioProcessingCommandType

                choices = [cmd.value for cmd in AudioProcessingCommandType]
                return self._ask_question(f"Select {field_name}:", choices=choices)
            if "AudioListeningCommandType" in type_name:
                from shared.schemas.audio_command import AudioListeningCommandType

                choices = [cmd.value for cmd in AudioListeningCommandType]
                return self._ask_question(f"Select {field_name}:", choices=choices)

        # Special handling for known dict fields
        if field_name == "params":
            default_str = self._default_text(field_name, "dict", default_value)
            value = self._ask_question(
                f"Enter {field_name} (dict[str, str | float | int | bool] | None):", default=default_str
            )
            return self._convert_value(value, "dict")

        # Handle basic types
        default_str = self._default_text(field_name, type_name, default_value)

        value = self._ask_question(f"Enter {field_name} ({type_name}):", default=default_str)

        # Convert to appropriate type
        return self._convert_value(value, type_name)

    def _default_text(self, field_name: str, type_name: str, default_value: object) -> str:
        """Offer the field's own default when it has one, else a generated one."""
        return str(default_value) if default_value is not None else self._get_default_for_field(field_name, type_name)

    def _get_default_for_field(self, field_name: str, type_name: str) -> str:
        """Get sensible defaults for common fields."""
        defaults = {
            "song_id": f"song-{uuid.uuid4().hex[:8]}",
            "user_id": f"user-{uuid.uuid4().hex[:6]}",
            "request_id": f"req-{uuid.uuid4().hex[:8]}",
            "version": "1.0",
            "timestamp": str(time()),
        }

        if field_name in defaults:
            return defaults[field_name]

        # Type-based defaults
        if "str" in type_name.lower():
            return f"test-{field_name}"
        if "int" in type_name.lower():
            return "1"
        if "float" in type_name.lower():
            return "1.0"
        if "bool" in type_name.lower():
            return "false"
        return ""

    def _parse_dict_value(self, value: str) -> dict[str, Any]:
        """Parse a string value into a dictionary."""
        if not value.strip():
            return {}

        # Try to parse as JSON first
        try:
            parsed: object = json.loads(value)
        except json.JSONDecodeError:
            pass
        else:
            if isinstance(parsed, dict):
                return parsed

        # If JSON fails, try Python literal evaluation
        import ast

        try:
            result = ast.literal_eval(value)
            if isinstance(result, dict):
                return result
        except (ValueError, SyntaxError):
            pass

        # Return empty dict if all parsing fails
        return {}

    def _parse_list_value(self, value: str) -> list[Any]:
        """Parse a string value into a list."""
        if not value.strip():
            return []

        # Try to parse as JSON first
        try:
            parsed: object = json.loads(value)
        except json.JSONDecodeError:
            pass
        else:
            if isinstance(parsed, list):
                return parsed

        # If JSON fails, try Python literal evaluation
        import ast

        try:
            result = ast.literal_eval(value)
            if isinstance(result, list):
                return result
        except (ValueError, SyntaxError):
            pass

        # Return empty list if all parsing fails
        return []

    def _convert_value(self, value: str, type_name: str) -> object:
        """Convert string input to appropriate type."""
        if not value:
            return None

        try:
            # Handle complex type annotations (e.g., "dict[str, Union[str, float, int, bool]] | None")
            type_lower = type_name.lower()

            if "int" in type_lower and "dict" not in type_lower and "list" not in type_lower:
                return int(value)
            if "float" in type_lower and "dict" not in type_lower and "list" not in type_lower:
                return float(value)
            if "bool" in type_lower:
                return value.lower() in ("true", "1", "yes", "y")
            if "dict" in type_lower:
                return self._parse_dict_value(value)
            if "list" in type_lower:
                return self._parse_list_value(value)
        except ValueError:  # not a number after all (json.JSONDecodeError is a ValueError too): keep the text
            return value
        return value

    def collect_message_data(self, schema_name: str) -> dict[str, Any]:
        """Collect message data from user input."""
        schema_class = self.schemas[schema_name]
        message_data = {}

        print(f"\n📝 Fill in {schema_name} fields")
        print("-" * 40)

        # Get the model fields
        fields = schema_class.model_fields

        for field_name, field_info in fields.items():
            field_type = field_info.annotation
            # A required field has no default (field_info.default is PydanticUndefined): offer a generated one.
            default_value = None if field_info.is_required() else field_info.get_default(call_default_factory=True)

            # Skip fields with defaults that we don't want to ask for
            if (
                field_name in ["timestamp", "version"]
                and default_value is not None
                and self._ask_yes_no(f"Use default value for {field_name}?", default=True)
            ):
                continue

            message_data[field_name] = self._get_field_value(field_name, field_type, default_value)

        return message_data

    async def send_message(self, topic: str, schema_name: str, message_data: dict[str, Any]) -> bool:
        """Send the message to Redpanda."""
        try:
            await self.client.connect()

            # Create the message object
            schema_class = self.schemas[schema_name]
            message_obj = schema_class(**message_data)

            # Send the message
            success = await self.client.send_message(
                topic, message=message_obj.model_dump_json(), key=str(message_data.get("song_id"))
            )

        except (RedpandaClientError, ValidationError) as e:
            print(f"\n❌ Error sending message: {e}")
            return False
        finally:
            with contextlib.suppress(RedpandaClientError):
                await self.client.disconnect()
        if success:
            print(f"\n✅ Message sent successfully to topic '{topic}'")
            print(f"📋 Schema: {schema_name}")
            print(f"📦 Message: {message_obj.model_dump_json()}")
        else:
            print(f"\n❌ Failed to send message to topic '{topic}'")
        return success

    async def run(self) -> None:
        """Run the interactive CLI."""
        print("🚀 Redpanda Message Sender CLI")
        print("=" * 50)
        print("Send test messages to Redpanda topics interactively")

        try:
            while True:
                # Select topic
                topic = await self.select_topic()

                # Select schema
                schema_name = self.select_schema()

                # Collect message data
                message_data = self.collect_message_data(schema_name)

                # Confirm and send
                print("\n📤 Ready to send:")
                print(f"   Topic: {topic}")
                print(f"   Schema: {schema_name}")
                print(f"   Data: {json.dumps(message_data, indent=2)}")

                if self._ask_yes_no("\nSend this message?", default=True):
                    success = await self.send_message(topic, schema_name, message_data)
                    if not success:
                        print("Failed to send message. Please check your Redpanda connection.")
                else:
                    print("Message cancelled.")

                # Ask if user wants to send another message
                if not self._ask_yes_no("\nSend another message?", default=True):
                    break

        except KeyboardInterrupt:
            print("\n\n👋 Goodbye!")
        except Exception as e:
            print(f"\n❌ Unexpected error: {e}")
            logger.exception("CLI error")


async def main() -> None:
    """Main entry point."""
    cli = RedpandaMessageCLI()
    await cli.run()


if __name__ == "__main__":
    asyncio.run(main())

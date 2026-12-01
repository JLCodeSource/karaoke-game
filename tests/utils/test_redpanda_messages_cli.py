# ruff: noqa: SLF001 - these tests pin the private helpers and state of the module they characterise
"""Characterisation: utils/redpanda_messages_cli.py, the interactive tool that sends test messages to Redpanda.

Input is scripted through ``input`` (and a stand-in for questionary where that is the point); sending goes to the real
Redpanda of shared/testing/servers.py, and the message is read back from the topic.
"""

import asyncio
import builtins
import importlib.util
import json
import re
import sys
import uuid
from collections.abc import Callable
from enum import Enum
from typing import Protocol

import pytest
from kafka import KafkaConsumer

from shared.schemas.audio_command import AudioProcessingCommandType
from shared.utils.redpanda import RedpandaClientError, RPConnectionError, kafka_auth_settings
from utils import redpanda_messages_cli as cli_module
from utils.redpanda_messages_cli import RedpandaMessageCLI


class Typed:
    """Scripted answers to ``input``; ``prompts`` records what was asked."""

    def __init__(self, *answers: str | BaseException) -> None:
        self.answers = list(answers)
        self.prompts: list[str] = []

    def __call__(self, prompt: str = "") -> str:
        self.prompts.append(prompt)
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer


class Script(Protocol):
    def __call__(self, *answers: str | BaseException) -> Typed: ...


class Install(Protocol):
    def __call__(self, answer: object = None, error: Exception | None = None) -> "FakeQuestionary": ...


@pytest.fixture
def typed(monkeypatch: pytest.MonkeyPatch) -> Script:
    """``typed("a", "b")`` makes the next prompts answer a, b (without questionary, which is switched off)."""
    monkeypatch.setattr(cli_module, "HAS_QUESTIONARY", False)

    def script(*answers: str | BaseException) -> Typed:
        fake = Typed(*answers)
        monkeypatch.setattr(builtins, "input", fake)
        return fake

    return script


class Question:
    def __init__(self, answer: object = None, error: Exception | None = None) -> None:
        self.answer, self.error = answer, error

    def ask(self) -> object:
        if self.error:
            raise self.error
        return self.answer


class FakeQuestionary:
    """Records the questions; every one answers ``answer`` or raises ``error``."""

    def __init__(self, answer: object = None, error: Exception | None = None) -> None:
        self.asked: list[tuple[str, str, object]] = []
        self.answer, self.error = answer, error

    def select(self, question: str, choices: list[str]) -> Question:
        self.asked.append(("select", question, choices))
        return Question(self.answer, self.error)

    def text(self, question: str, default: str) -> Question:
        self.asked.append(("text", question, default))
        return Question(self.answer, self.error)

    def confirm(self, question: str, default: bool) -> Question:  # noqa: FBT001 - questionary's own signature
        self.asked.append(("confirm", question, default))
        return Question(self.answer, self.error)


@pytest.fixture
def questionary(monkeypatch: pytest.MonkeyPatch) -> Install:
    def install(answer: object = None, error: Exception | None = None) -> FakeQuestionary:
        fake = FakeQuestionary(answer, error)
        monkeypatch.setattr(cli_module, "HAS_QUESTIONARY", True)
        monkeypatch.setattr(cli_module, "questionary", fake, raising=False)
        return fake

    return install


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch) -> RedpandaMessageCLI:
    monkeypatch.setenv("REDPANDA_BROKERS", "127.0.0.1:1")
    return RedpandaMessageCLI()


def test_without_questionary_installed_the_tool_asks_through_input(monkeypatch: pytest.MonkeyPatch) -> None:
    """A fresh copy of the module, imported where questionary is missing (the tool still works without it)."""
    monkeypatch.setitem(sys.modules, "questionary", None)  # an import of it now raises ImportError
    spec = importlib.util.spec_from_file_location("cli_without_questionary", cli_module.__file__)
    assert spec is not None
    assert spec.loader is not None
    bare = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bare)
    assert bare.HAS_QUESTIONARY is False


# setup ---------------------------------------------------------------------------------------------------------------


def test_the_cli_offers_the_two_audio_schemas_and_the_command_topic(cli: RedpandaMessageCLI) -> None:
    assert list(cli.schemas) == ["AudioProcessingCommand", "AudioListeningCommand"]
    assert cli.topics == ["audio-commands"]


# questions -----------------------------------------------------------------------------------------------------------


def test_a_choice_goes_to_questionary_select_when_it_is_there(cli: RedpandaMessageCLI, questionary: Install) -> None:
    fake = questionary("b")
    assert cli._ask_question("Pick:", choices=["a", "b"]) == "b"
    assert fake.asked == [("select", "Pick:", ["a", "b"])]


def test_free_text_goes_to_questionary_text_when_it_is_there(cli: RedpandaMessageCLI, questionary: Install) -> None:
    fake = questionary("hello")
    assert cli._ask_question("Say:", default="hi") == "hello"
    assert fake.asked == [("text", "Say:", "hi")]


def test_a_questionary_that_cannot_run_in_this_event_loop_is_given_up_for_input(
    cli: RedpandaMessageCLI, questionary: Install, typed: Script
) -> None:
    questionary(error=RuntimeError("loop"))
    answers = typed("2", "typed")  # typed() switches questionary off, so switch it on again below
    cli_module.HAS_QUESTIONARY = True
    assert cli._ask_question("Pick:", choices=["a", "b"]) == "b"
    assert cli_module.HAS_QUESTIONARY is False  # and it stays off for the rest of the run
    assert cli._ask_question("Say:", default="hi") == "typed"
    assert answers.prompts == ["Enter choice number: ", "Say: [hi]: "]


def test_free_text_falls_back_to_input_when_questionary_text_cannot_run(
    cli: RedpandaMessageCLI, questionary: Install, typed: Script
) -> None:
    questionary(error=RuntimeError("loop"))
    typed("typed")
    cli_module.HAS_QUESTIONARY = True
    assert cli._ask_question("Say:") == "typed"
    assert cli_module.HAS_QUESTIONARY is False


def test_a_choice_is_a_number_asked_until_it_is_valid(
    cli: RedpandaMessageCLI, typed: Script, capsys: pytest.CaptureFixture[str]
) -> None:
    typed("0", "9", "two", "2")
    assert cli._ask_question("Pick:", choices=["a", "b"]) == "b"
    shown = capsys.readouterr().out
    assert "1. a" in shown
    assert "2. b" in shown
    assert shown.count("Invalid choice. Try again.") == 2
    assert shown.count("Please enter a valid number.") == 1


def test_free_text_without_an_answer_takes_the_default(cli: RedpandaMessageCLI, typed: Script) -> None:
    typed("", "  spaced  ")
    assert cli._ask_question("Say:", default="dflt") == "dflt"
    assert cli._ask_question("Say:", default="dflt") == "spaced"


def test_yes_no_goes_to_questionary_confirm_when_it_is_there(cli: RedpandaMessageCLI, questionary: Install) -> None:
    fake = questionary(False)  # noqa: FBT003 - the answer
    assert cli._ask_yes_no("Sure?", default=False) is False
    assert fake.asked == [("confirm", "Sure?", False)]


def test_yes_no_falls_back_to_input_when_questionary_cannot_run(
    cli: RedpandaMessageCLI, questionary: Install, typed: Script
) -> None:
    questionary(error=RuntimeError("loop"))
    answers = typed("y")
    cli_module.HAS_QUESTIONARY = True
    assert cli._ask_yes_no("Sure?") is True
    assert cli_module.HAS_QUESTIONARY is False
    assert answers.prompts == ["Sure? [Y/n]: "]


@pytest.mark.parametrize(
    ("answer", "default", "expected"),
    [("", True, True), ("", False, False), ("y", False, True), ("YES", False, True), ("true", False, True),
     ("1", False, True), ("n", True, False), ("no", True, False), ("anything", True, False)],
)  # fmt: skip
def test_yes_no_by_input(*, answer: str, default: bool, expected: bool, cli: RedpandaMessageCLI, typed: Script) -> None:
    answers = typed(answer)
    assert cli._ask_yes_no("Sure?", default=default) is expected
    assert answers.prompts == [f"Sure? [{'Y/n' if default else 'y/N'}]: "]


# topic and schema ----------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_select_topic_takes_a_listed_topic_or_a_custom_one(cli: RedpandaMessageCLI, typed: Script) -> None:
    answers = typed("1", "2", "my-topic")
    assert await cli.select_topic() == "audio-commands"
    assert await cli.select_topic() == "my-topic"
    assert answers.prompts == ["Enter choice number: ", "Enter choice number: ", "Enter custom topic name: []: "]


def test_select_schema_lists_the_schema_names(cli: RedpandaMessageCLI, typed: Script) -> None:
    typed("2")
    assert cli.select_schema() == "AudioListeningCommand"


# fields --------------------------------------------------------------------------------------------------------------


class OtherCommandType(Enum):
    ONE = "one"


class ListeningLike(Enum):
    PLAY = "play"


def test_the_processing_command_field_is_chosen_from_the_enum(cli: RedpandaMessageCLI, typed: Script) -> None:
    typed("3")
    assert cli._get_field_value("command", AudioProcessingCommandType) == "extract_melody"


def test_the_listening_command_field_is_chosen_from_its_enum(cli: RedpandaMessageCLI, typed: Script) -> None:
    from shared.schemas.audio_command import AudioListeningCommandType

    typed("2")
    assert cli._get_field_value("command", AudioListeningCommandType) == "shift"


def test_a_command_of_another_enum_is_asked_as_plain_text(cli: RedpandaMessageCLI, typed: Script) -> None:
    answers = typed("x")
    assert cli._get_field_value("command", OtherCommandType) == "x"
    assert answers.prompts == ["Enter command (OtherCommandType): []: "]


def test_params_are_asked_as_a_dict_and_parsed(cli: RedpandaMessageCLI, typed: Script) -> None:
    answers = typed('{"speed": 1.5}', "")
    assert cli._get_field_value("params", dict, None) == {"speed": 1.5}
    assert cli._get_field_value("params", dict, {"a": 1}) == {"a": 1}  # no answer: the default, shown as text, is parsed
    assert answers.prompts[0] == "Enter params (dict[str, str | float | int | bool] | None): []: "
    assert "{'a': 1}" in answers.prompts[1]


def test_a_plain_field_is_asked_with_a_default_by_its_name_and_converted(cli: RedpandaMessageCLI, typed: Script) -> None:
    answers = typed("7", "1.5")
    assert cli._get_field_value("count", int) == 7
    assert cli._get_field_value("ratio", float, 2.0) == 1.5
    assert answers.prompts == ["Enter count (int): [1]: ", "Enter ratio (float): [2.0]: "]


def test_a_field_whose_type_has_no_name_is_asked_by_its_text(cli: RedpandaMessageCLI, typed: Script) -> None:
    answers = typed("")
    assert cli._get_field_value("note", str | None) == "test-note"
    assert answers.prompts == ["Enter note (str | None): [test-note]: "]


def test_defaults_by_field_name_and_by_type(cli: RedpandaMessageCLI) -> None:
    assert cli._get_default_for_field("song_id", "str").startswith("song-")
    assert cli._get_default_for_field("user_id", "str").startswith("user-")
    assert cli._get_default_for_field("request_id", "str").startswith("req-")
    assert cli._get_default_for_field("version", "str") == "1.0"
    assert float(cli._get_default_for_field("timestamp", "float")) > 0
    assert cli._get_default_for_field("name", "str") == "test-name"
    assert cli._get_default_for_field("n", "int") == "1"
    assert cli._get_default_for_field("x", "float") == "1.0"
    assert cli._get_default_for_field("flag", "bool") == "false"
    assert cli._get_default_for_field("thing", "Widget") == ""


@pytest.mark.parametrize(
    ("text", "expected"),
    [("", {}), ("  ", {}), ('{"a": 1}', {"a": 1}), ("{'a': 1}", {"a": 1}), ("[1]", {}), ("nonsense", {}), ("{'a': ", {})],
)
def test_parse_dict_value(text: str, expected: dict[str, int], cli: RedpandaMessageCLI) -> None:
    assert cli._parse_dict_value(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [("", []), ("  ", []), ("[1, 2]", [1, 2]), ("['a', 'b']", ["a", "b"]), ('{"a": 1}', []), ("nonsense", []), ("[1, ", [])],
)
def test_parse_list_value(text: str, expected: list[int | str], cli: RedpandaMessageCLI) -> None:
    assert cli._parse_list_value(text) == expected


@pytest.mark.parametrize(
    ("text", "type_name", "expected"),
    [
        ("", "int", None),
        ("5", "int", 5),
        ("2.5", "float", 2.5),
        ("abc", "int", "abc"),  # not a number after all: the text is kept
        ("YES", "bool", True),
        ("y", "bool", True),
        ("1", "bool", True),
        ("no", "bool", False),
        ('{"a": 1}', "dict[str, int] | None", {"a": 1}),
        ("[1]", "list[int]", [1]),
        ("text", "str", "text"),
    ],
)
def test_convert_value(text: str, type_name: str, expected: object, cli: RedpandaMessageCLI) -> None:
    assert cli._convert_value(text, type_name) == expected


# collecting ----------------------------------------------------------------------------------------------------------


def test_collecting_asks_for_every_field_and_offers_the_defaults_of_timestamp_and_version(
    cli: RedpandaMessageCLI, typed: Script
) -> None:
    answers = typed("s1", "u1", "1", "", "r1", "y", "n", "9.5")
    # song_id, user_id, command, params, request_id; then "use the default" for timestamp (y) and version (n, so asked)
    data = cli.collect_message_data("AudioProcessingCommand")
    assert data == {"song_id": "s1", "user_id": "u1", "command": "split", "params": None, "request_id": "r1", "version": "9.5"}
    assert "Use default value for timestamp? [Y/n]: " in answers.prompts


def test_a_required_field_offers_a_generated_default_not_pydantics_undefined_marker(
    cli: RedpandaMessageCLI, typed: Script
) -> None:
    answers = typed("", "", "1", "", "", "y", "y")
    cli.collect_message_data("AudioProcessingCommand")
    assert re.search(r"\[song-[0-9a-f]{8}\]: $", answers.prompts[0])
    assert all("PydanticUndefined" not in prompt for prompt in answers.prompts)
    assert answers.prompts[1].startswith("Enter user_id")
    assert "[None]" not in answers.prompts[1]


# sending -------------------------------------------------------------------------------------------------------------


def read_topic(brokers: str, topic: str) -> list[dict[str, object]]:
    consumer = KafkaConsumer(
        topic,
        bootstrap_servers=[brokers],
        auto_offset_reset="earliest",
        consumer_timeout_ms=15000,
        group_id=None,
        **kafka_auth_settings(),
    )
    try:
        for record in consumer:
            envelope: dict[str, object] = json.loads(record.value)
            return [envelope, {"key": record.key.decode() if record.key else None}]
    finally:
        consumer.close()
    return []


@pytest.mark.asyncio
async def test_send_message_puts_the_validated_message_on_the_topic(
    redpanda: str, new_topic: Callable[[str], str], capsys: pytest.CaptureFixture[str]
) -> None:
    topic = new_topic("audio-commands")
    cli = RedpandaMessageCLI()
    sent = await cli.send_message(topic, "AudioProcessingCommand", {"song_id": "s-1", "command": "split"})
    assert sent is True
    shown = capsys.readouterr().out
    assert f"Message sent successfully to topic '{topic}'" in shown
    assert "Schema: AudioProcessingCommand" in shown
    envelope, meta = await asyncio.to_thread(read_topic, redpanda, topic)
    assert json.loads(str(envelope["content"]))["song_id"] == "s-1"
    assert meta["key"] == "s-1"
    assert await cli.client.is_connected() is False  # it disconnects after sending


@pytest.mark.asyncio
async def test_send_message_reports_a_message_that_does_not_validate(
    new_topic: Callable[[str], str], capsys: pytest.CaptureFixture[str]
) -> None:
    cli = RedpandaMessageCLI()
    assert await cli.send_message(new_topic("audio-commands"), "AudioProcessingCommand", {"command": "dance"}) is False
    assert "Error sending message" in capsys.readouterr().out


@pytest.mark.asyncio
async def test_send_message_reports_a_connection_it_cannot_make(
    cli: RedpandaMessageCLI, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def refuse() -> None:
        msg = "no brokers"
        raise RPConnectionError(msg)

    async def broken_disconnect() -> None:
        msg = "already gone"
        raise RedpandaClientError(msg)

    monkeypatch.setattr(cli.client, "connect", refuse)
    monkeypatch.setattr(cli.client, "disconnect", broken_disconnect)  # a failing clean-up does not hide the error
    assert await cli.send_message("t", "AudioProcessingCommand", {"song_id": "s", "command": "split"}) is False
    assert "Error sending message: no brokers" in capsys.readouterr().out


@pytest.mark.asyncio
async def test_send_message_says_so_when_the_client_reports_it_did_not_send(
    cli: RedpandaMessageCLI, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def nothing() -> None:
        return None

    async def not_sent(*_args: object, **_kwargs: object) -> bool:
        return False

    monkeypatch.setattr(cli.client, "connect", nothing)
    monkeypatch.setattr(cli.client, "disconnect", nothing)
    monkeypatch.setattr(cli.client, "send_message", not_sent)
    assert await cli.send_message("t", "AudioProcessingCommand", {"song_id": "s", "command": "split"}) is False
    assert "Failed to send message to topic 't'" in capsys.readouterr().out


# the loop ------------------------------------------------------------------------------------------------------------


class Sends:
    """What the loop sent, with the real send replaced (the real one is tested above); ``ok`` is what a send reports."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, str, dict[str, object]]] = []
        self.ok = True

    async def __call__(self, topic: str, schema: str, data: dict[str, object]) -> bool:
        self.sent.append((topic, schema, data))
        return self.ok


@pytest.fixture
def sends(cli: RedpandaMessageCLI, monkeypatch: pytest.MonkeyPatch) -> Sends:
    fake = Sends()
    monkeypatch.setattr(cli, "send_message", fake)
    return fake


@pytest.mark.asyncio
async def test_run_sends_a_message_then_stops_when_not_asked_for_another(
    cli: RedpandaMessageCLI,
    typed: Script,
    sends: Sends,
    capsys: pytest.CaptureFixture[str],
) -> None:
    typed("1", "1", "s-1", "", "1", "", "", "y", "y", "y", "n", "y", "n")  # ...timestamp, version defaults, send, no more
    await cli.run()
    assert [(topic, schema, data["song_id"]) for topic, schema, data in sends.sent] == [
        ("audio-commands", "AudioProcessingCommand", "s-1")
    ]
    shown = capsys.readouterr().out
    assert "Redpanda Message Sender CLI" in shown
    assert "Topic: audio-commands" in shown
    assert "Failed to send message" not in shown


@pytest.mark.asyncio
async def test_run_goes_round_again_and_says_when_a_send_failed(
    cli: RedpandaMessageCLI,
    typed: Script,
    sends: Sends,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sends.ok = False
    one = ["1", "1", "s-1", "", "1", "", "", "y", "y", "y"]  # ends with "send it"
    typed(*one, "y", "n", *one[:-1], "n", "n")  # again; second time the send is cancelled; then stop
    await cli.run()
    shown = capsys.readouterr().out
    assert len(sends.sent) == 1
    assert "Failed to send message. Please check your Redpanda connection." in shown
    assert "Message cancelled." in shown


@pytest.mark.asyncio
async def test_run_says_goodbye_on_ctrl_c(cli: RedpandaMessageCLI, typed: Script, capsys: pytest.CaptureFixture[str]) -> None:
    typed(KeyboardInterrupt())
    await cli.run()
    assert "Goodbye!" in capsys.readouterr().out


@pytest.mark.asyncio
async def test_run_reports_an_unexpected_error_and_ends(
    cli: RedpandaMessageCLI, typed: Script, capsys: pytest.CaptureFixture[str]
) -> None:
    typed(EOFError("input closed"))
    await cli.run()
    assert "Unexpected error: input closed" in capsys.readouterr().out


@pytest.mark.asyncio
async def test_main_creates_the_cli_and_runs_it(monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[str] = []

    async def run(self: RedpandaMessageCLI) -> None:
        ran.append(f"{type(self).__name__}-{uuid.uuid4().hex[:0]}")

    monkeypatch.setenv("REDPANDA_BROKERS", "127.0.0.1:1")
    monkeypatch.setattr(RedpandaMessageCLI, "run", run)
    await cli_module.main()
    assert ran == ["RedpandaMessageCLI-"]

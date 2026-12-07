"""
Redpanda's schema registry: the Pydantic models of ``shared/schemas`` registered as JSON Schemas, one subject per topic.

Subjects are named ``<topic>-value`` (the registry's default naming). Registering the same schema again returns the
same id; a changed one is checked against the registry's compatibility rule and refused when it would break
consumers. The message bodies stay plain JSON, so a console or ``rpk topic consume`` can still read them; each record
carries its schema's id in the ``schema-id`` header.
"""

import json
import os
import ssl

import httpx
from pydantic import BaseModel

from shared.config import AUDIO_COMMANDS_TOPIC, LYRICS_EVENTS_TOPIC, MELODY_EVENTS_TOPIC, SEPARATED_EVENTS_TOPIC
from shared.json_types import JSONObject
from shared.schemas.audio_command import AudioProcessingCommand
from shared.schemas.lyrics_event import LyricsEvent
from shared.schemas.melody_event import MelodyEvent
from shared.schemas.separated_event import SeparatedEvent

SCHEMA_ID_HEADER = "schema-id"
CONTENT_TYPE = "application/vnd.schemaregistry.v1+json"

# What each topic carries: the models the services publish on them
TOPIC_MODELS: dict[str, type[BaseModel]] = {
    AUDIO_COMMANDS_TOPIC: AudioProcessingCommand,
    SEPARATED_EVENTS_TOPIC: SeparatedEvent,
    MELODY_EVENTS_TOPIC: MelodyEvent,
    LYRICS_EVENTS_TOPIC: LyricsEvent,
}


class SchemaRegistryError(Exception):
    """The registry could not be reached, or refused a schema."""


def subject_for(topic: str) -> str:
    return f"{topic}-value"


def basic_auth() -> httpx.BasicAuth | None:
    """The registry's HTTP basic login: the broker's own (REDPANDA_SASL_USER and REDPANDA_SASL_PASSWORD), or none."""
    user, password = os.getenv("REDPANDA_SASL_USER"), os.getenv("REDPANDA_SASL_PASSWORD")
    return httpx.BasicAuth(user, password) if user and password else None


def tls_verify() -> ssl.SSLContext | bool:
    """How a client checks the registry's certificate: against REDPANDA_TLS_CA (the CA of ops/redpanda-tls.sh), else the
    system's CAs. Plain http URLs ignore it."""
    ca_file = os.getenv("REDPANDA_TLS_CA")
    return ssl.create_default_context(cafile=ca_file) if ca_file else True


class SchemaRegistry:
    """A small synchronous client of the registry's REST API (the callers run it in a thread)."""

    def __init__(self, url: str, timeout: float = 10.0) -> None:
        self.url = url.rstrip("/")
        self.timeout = timeout

    def _request(self, method: str, path: str, body: JSONObject | None = None) -> JSONObject:
        try:
            response = httpx.request(
                method,
                f"{self.url}{path}",
                json=body,
                headers={"Content-Type": CONTENT_TYPE},
                auth=basic_auth(),
                verify=tls_verify(),
                timeout=self.timeout,
            )
            response.raise_for_status()
            reply = response.json()
        except (httpx.HTTPError, ValueError) as err:
            msg = f"Schema registry {method} {path} failed: {err}"
            raise SchemaRegistryError(msg) from err
        if not isinstance(reply, dict):
            msg = f"Schema registry {method} {path} returned {type(reply).__name__}, not an object"
            raise SchemaRegistryError(msg)
        return reply

    def register(self, topic: str, model: type[BaseModel]) -> int:
        """Register ``model``'s JSON Schema for ``topic``; the schema's id."""
        schema = json.dumps(model.model_json_schema(), sort_keys=True)
        reply = self._request("POST", f"/subjects/{subject_for(topic)}/versions", {"schemaType": "JSON", "schema": schema})
        schema_id = reply.get("id")
        if not isinstance(schema_id, int):
            msg = f"Schema registry gave no id for {topic}: {reply}"
            raise SchemaRegistryError(msg)
        return schema_id

    def schema_text(self, schema_id: int) -> str:
        """The schema stored under ``schema_id``."""
        schema = self._request("GET", f"/schemas/ids/{schema_id}").get("schema")
        if not isinstance(schema, str):
            msg = f"Schema registry has no schema {schema_id}"
            raise SchemaRegistryError(msg)
        return schema

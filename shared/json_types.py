"""Types for JSON as it comes off the wire or out of a JSON column: check the shape before relying on it."""

from typing import TypeAlias  # the services on Python 3.11 cannot use the `type` statement

JSONValue: TypeAlias = str | int | float | bool | None | list["JSONValue"] | dict[str, "JSONValue"]
JSONObject: TypeAlias = dict[str, JSONValue]

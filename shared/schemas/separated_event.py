from enum import Enum
from time import time

from pydantic import BaseModel, Field


class SeparatedEventStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETE = "complete"
    ERROR = "error"


class SeparatedEvent(BaseModel):
    song_id: str
    user_id: str | None = None
    status: SeparatedEventStatus = SeparatedEventStatus.COMPLETE
    error: str | None = None
    timestamp: float = Field(default_factory=time)
    request_id: str | None = None
    version: str = "1.0"
    option: str | None = None  # the separation option this event is about
    later: bool = False  # a run of one of the song's other options, after the first made it playable

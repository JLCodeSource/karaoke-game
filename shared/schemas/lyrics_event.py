from enum import Enum
from time import time

from pydantic import BaseModel, Field


class LyricsEventStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETE = "complete"
    ERROR = "error"


class LyricsEvent(BaseModel):
    song_id: str
    user_id: str | None = None
    status: LyricsEventStatus = LyricsEventStatus.COMPLETE
    language: str | None = None
    error: str | None = None
    timestamp: float = Field(default_factory=time)
    request_id: str | None = None
    version: str = "1.0"

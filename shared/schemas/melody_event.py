from enum import Enum
from time import time

from pydantic import BaseModel, Field


class MelodyEventStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETE = "complete"
    ERROR = "error"


class MelodyEvent(BaseModel):
    song_id: str
    user_id: str | None = None
    melody: list[dict[str, float | int]] | None = None  # or list[float] if using pitch values
    midi_minio_key: str | None = None
    json_minio_key: str | None = None
    status: MelodyEventStatus = MelodyEventStatus.COMPLETE
    error: str | None = None
    timestamp: float = Field(default_factory=time)
    request_id: str | None = None
    version: str = "1.0"

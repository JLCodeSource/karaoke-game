from enum import Enum
from time import time

from pydantic import BaseModel, Field


class AudioProcessingCommandType(str, Enum):
    SPLIT = "split"
    CONVERT = "convert"
    EXTRACT_MELODY = "extract_melody"


class AudioListeningCommandType(str, Enum):
    PLAY = "play"
    SHIFT = "shift"
    RESTART = "restart"


class AudioProcessingCommand(BaseModel):
    song_id: str
    user_id: str | None = None
    command: AudioProcessingCommandType
    params: dict[str, str | float | int | bool] | None = None
    request_id: str | None = None
    timestamp: float = Field(default_factory=time)
    version: str = "1.0"


class AudioListeningCommand(BaseModel):
    song_id: str
    user_id: str | None = None
    command: AudioListeningCommandType
    params: dict[str, str | float | int | bool] | None = None
    request_id: str | None = None
    timestamp: float = Field(default_factory=time)
    version: str = "1.0"

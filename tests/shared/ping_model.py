"""One small event model for the tests that need a topic's schema without caring which."""

from pydantic import BaseModel


class Ping(BaseModel):  # type: ignore[explicit-any]  # pydantic's metaclass is typed with Any
    song_id: str

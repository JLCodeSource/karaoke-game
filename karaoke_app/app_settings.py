"""Settings an administrator changes in the app (the Admin page), kept in the database.

A setting not stored here falls back to its environment variable. Secrets are encrypted with a key derived from
KARAOKE_API_KEY, so a copy of the database alone does not hold them; changing that key means entering them again.
"""

import base64
import hashlib
import os
from datetime import datetime
from typing import Literal

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import DateTime, Text, delete, func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from catalog import Base
from shared.utils.logger import logger

ACOUSTID_KEY = "acoustid_key"
RENAMING = "allow_renaming"

type Source = Literal["app", "env"]


class NoEncryptionKeyError(RuntimeError):
    """There is no KARAOKE_API_KEY to encrypt a secret with."""


class AppSetting(Base):
    __tablename__ = "app_settings"

    name: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


def _cipher() -> Fernet:
    secret = os.getenv("KARAOKE_API_KEY")
    if not secret:
        msg = "KARAOKE_API_KEY is not set, so a secret cannot be stored"
        raise NoEncryptionKeyError(msg)
    derived = hashlib.sha256(b"karaoke app settings\0" + secret.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(derived))


class AppSettings:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.sessions = sessions

    async def store_secret(self, name: str, value: str) -> None:
        await self._store(name, _cipher().encrypt(value.encode()).decode())

    async def store_switch(self, name: str, *, on: bool) -> None:
        await self._store(name, "on" if on else "off")

    async def switch(self, name: str) -> bool | None:
        """The stored switch, or None when it was never set."""
        value = await self._value(name)
        return None if value is None else value == "on"

    async def _store(self, name: str, value: str) -> None:
        row = insert(AppSetting).values(name=name, value=value)
        row = row.on_conflict_do_update(index_elements=[AppSetting.name], set_={"value": value, "updated_at": func.now()})
        async with self.sessions() as session, session.begin():
            await session.execute(row)

    async def secret(self, name: str) -> str | None:
        """The stored secret, or None when there is none or it was sealed with another KARAOKE_API_KEY."""
        sealed = await self._value(name)
        if sealed is None:
            return None
        try:
            return _cipher().decrypt(sealed.encode()).decode()
        except (InvalidToken, NoEncryptionKeyError):
            logger.warning("The stored %s cannot be read with this KARAOKE_API_KEY: enter it again", name)
            return None

    async def _value(self, name: str) -> str | None:
        async with self.sessions() as session:
            row = await session.get(AppSetting, name)
        return None if row is None else row.value

    async def remove(self, name: str) -> None:
        async with self.sessions() as session, session.begin():
            await session.execute(delete(AppSetting).where(AppSetting.name == name))


async def secret_and_source(settings: AppSettings | None, name: str, variable: str) -> tuple[str, Source | None]:
    """The secret in force and where it comes from: the one stored in the app, else the environment ``variable``."""
    stored = await settings.secret(name) if settings is not None else None
    if stored:
        return stored, "app"
    value = os.getenv(variable, "").strip()
    return value, "env" if value else None


async def renaming_allowed(settings: AppSettings | None) -> bool:
    """Whether an administrator allows renaming music files. Until one chooses, MUSIC_READ_ONLY=false means yes."""
    stored = await settings.switch(RENAMING) if settings is not None else None
    if stored is not None:
        return stored
    return os.getenv("MUSIC_READ_ONLY", "").strip().lower() == "false"


def music_forced_read_only() -> bool:
    """MUSIC_READ_ONLY says the music folder is mounted read-only (anything but unset or "false")."""
    return os.getenv("MUSIC_READ_ONLY", "").strip().lower() not in ("", "false")

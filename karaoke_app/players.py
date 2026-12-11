"""
Players: a name, a password (Argon2id), and sign-in sessions.

A session is a random token in an HttpOnly cookie; only its SHA-256 is stored, so a copy of the database cannot be
used to sign in. Checking a password costs the same whether or not the name exists, so timing does not reveal which
names are taken. Hashes made with older Argon2 settings are upgraded on the next successful sign-in.
"""

import hashlib
import json
import secrets
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import (
    Boolean,
    DateTime,
    Exists,
    ForeignKey,
    Index,
    String,
    Text,
    delete,
    exists,
    false,
    func,
    select,
    true,
    update,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, QueryableAttribute, mapped_column

from catalog import Base

MAX_NAME = 24
MIN_PASSWORD = 10
MAX_PASSWORD = 1024
SESSION_DAYS = 30
TOTP_ISSUER = "Karaoke"
TOTP_STEP = 30  # seconds per code
SECOND_FACTORS = ("totp", "passkey")  # the credential kinds that let a player be a host

_hasher = PasswordHasher()  # Argon2id with the library's current recommended cost
_DUMMY_HASH = _hasher.hash("not a real password: equalises timing for unknown names")


class Player(Base):
    __tablename__ = "players"

    player_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    name: Mapped[str] = mapped_column(String(MAX_NAME))
    name_key: Mapped[str] = mapped_column(String(MAX_NAME), unique=True)
    is_host: Mapped[bool] = mapped_column(Boolean, server_default=false(), default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    is_admin: Mapped[bool] = mapped_column(Boolean, server_default=false(), default=False)  # always a host as well
    approved: Mapped[bool] = mapped_column(Boolean, server_default=true(), default=True)  # False: waiting for an admin
    disabled: Mapped[bool] = mapped_column(Boolean, server_default=false(), default=False)
    last_sign_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    must_change_password: Mapped[bool] = mapped_column(Boolean, server_default=false(), default=False)  # after a reset


class Credential(Base):
    __tablename__ = "credentials"
    __table_args__ = (Index("ix_credentials_player_kind", "player_id", "kind"),)

    credential_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    player_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("players.player_id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(16))
    secret: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PlayerSession(Base):
    __tablename__ = "player_sessions"
    __table_args__ = (Index("ix_player_sessions_player_id", "player_id"),)

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    player_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("players.player_id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    second_factor: Mapped[bool] = mapped_column(Boolean, server_default=false(), default=False)


@dataclass(frozen=True)
class PlayerInfo:
    player_id: str
    name: str
    pending: bool = field(default=False, compare=False)  # waiting for an administrator's approval
    disabled: bool = field(default=False, compare=False)  # shut out by an administrator
    must_change_password: bool = field(default=False, compare=False)  # signed in with a password that was reset

    @property
    def held_back(self) -> bool:
        """Waiting for approval, or yet to choose a new password: the open routes treat such an account as a guest."""
        return self.pending or self.must_change_password


class NameTakenError(ValueError):
    pass


class BadInputError(ValueError):
    pass


class RuleBrokenError(BadInputError):
    """A sign-up rule the request broke; its message is written for the caller and shown to them as it is."""


class UnknownPlayerError(LookupError):
    pass


class SecondFactorNeededError(ValueError):
    """Only a player with an authenticator app or a passkey may be a host."""


@dataclass(frozen=True)
class Account:
    """What the Admin page shows of a player."""

    player_id: str
    name: str
    role: str  # "admin", "host" or "player"
    status: str  # "disabled", "pending" or "active"
    second_factor: bool
    last_sign_in: datetime | None


class LastAdminError(ValueError):
    """The change would leave no administrator who can sign in."""


class NotApprovedError(ValueError):
    """The account is still waiting for an administrator's approval."""


class AdminIsHostError(ValueError):
    """An administrator is always a host: demote them before taking the host role away."""


def tidy_name(name: str) -> str:
    return " ".join(str(name).split())[:MAX_NAME]


def name_key(name: str) -> str:
    """The form a name is stored and matched in: tidied and case-folded, so "ann " and "Ann" are one player."""
    return tidy_name(name).casefold()


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _has_second_factor(player_id: QueryableAttribute[uuid.UUID] | uuid.UUID) -> Exists:
    """Whether the player has an authenticator app or a passkey: what a host must have."""
    return exists().where(Credential.player_id == player_id, Credential.kind.in_(SECOND_FACTORS))


def _info(player: Player) -> PlayerInfo:
    return PlayerInfo(
        str(player.player_id),
        player.name,
        pending=not player.approved,
        disabled=player.disabled,
        must_change_password=player.must_change_password,
    )


def _tidy_new_account(name: str, password: str) -> str:
    """The name as stored, or RuleBrokenError when the name or the password breaks a rule of sign-up."""
    name = tidy_name(name)
    if not name:
        msg = "A name is needed"
        raise RuleBrokenError(msg)
    _require_long_enough(password)
    return name


def _require_long_enough(password: str) -> None:
    if not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
        msg = f"The password needs at least {MIN_PASSWORD} characters"
        raise RuleBrokenError(msg)


class Accounts:
    def __init__(self, sessions: async_sessionmaker[AsyncSession], clock: Callable[[], float] = time.time) -> None:
        self.sessions = sessions
        self.clock = clock  # seconds since the epoch, for the authenticator codes' time steps

    async def register(self, name: str, password: str, *, pending: bool = False) -> PlayerInfo:
        """A new player with a password.

        RuleBrokenError for a bad name or password; NameTakenError if the name (ignoring case) is in use.
        """
        name = _tidy_new_account(name, password)
        player = Player(player_id=uuid.uuid4(), name=name, name_key=name_key(name), approved=not pending)
        secret = _hasher.hash(password)
        try:
            async with self.sessions() as session, session.begin():
                session.add(player)
                await session.flush()
                session.add(Credential(credential_id=uuid.uuid4(), player_id=player.player_id, kind="password", secret=secret))
        except IntegrityError as err:
            raise NameTakenError(name) from err
        return _info(player)

    async def check_password(self, name: str, password: str) -> PlayerInfo | None:
        """The player when the name and password match, else None (in about the same time either way)."""
        async with self.sessions() as session, session.begin():
            row = (
                await session.execute(
                    select(Player, Credential)
                    .join(Credential, Credential.player_id == Player.player_id)
                    .where(Player.name_key == name_key(name), Credential.kind == "password")
                )
            ).first()
            stored = row[1].secret if row else _DUMMY_HASH
            try:
                _hasher.verify(stored, password[:MAX_PASSWORD])
            except (VerificationError, InvalidHashError):
                return None
            if row is None:
                return None
            if _hasher.check_needs_rehash(stored):
                row[1].secret = _hasher.hash(password)
            return _info(row[0])

    async def start_session(self, player_id: str, *, days: int = SESSION_DAYS, second_factor: bool = False) -> str:
        """A new sign-in for the player: returns the token for the cookie."""
        token = secrets.token_urlsafe(32)
        async with self.sessions() as session, session.begin():
            await session.execute(delete(PlayerSession).where(PlayerSession.expires_at <= func.now()))
            await session.execute(
                update(Player).where(Player.player_id == uuid.UUID(player_id)).values(last_sign_in_at=func.now())
            )
            session.add(
                PlayerSession(
                    token_hash=_token_hash(token),
                    player_id=uuid.UUID(player_id),
                    expires_at=datetime.now(UTC) + timedelta(days=days),
                    second_factor=second_factor,
                )
            )
        return token

    async def player_for(self, token: str | None) -> PlayerInfo | None:
        """Who a session token belongs to, while it has not expired."""
        if not token:
            return None
        async with self.sessions() as session:
            row = (
                await session.execute(
                    select(Player)
                    .join(PlayerSession, PlayerSession.player_id == Player.player_id)
                    .where(
                        PlayerSession.token_hash == _token_hash(token),
                        PlayerSession.expires_at > func.now(),
                        ~Player.disabled,
                    )
                )
            ).scalar_one_or_none()
            return _info(row) if row else None

    async def host_for(self, token: str | None) -> PlayerInfo | None:
        """The host a session token belongs to, when it was started with a second factor the host still has."""
        return await self._holder(token, Player.is_host)

    async def _holder(self, token: str | None, role: Mapped[bool]) -> PlayerInfo | None:
        """The holder of ``role`` whose second-factor session this is."""
        if not token:
            return None
        query = (
            select(Player)
            .join(PlayerSession, PlayerSession.player_id == Player.player_id)
            .where(
                PlayerSession.token_hash == _token_hash(token),
                PlayerSession.expires_at > func.now(),
                PlayerSession.second_factor,
                role,
                Player.approved,
                ~Player.disabled,
                ~Player.must_change_password,
                _has_second_factor(Player.player_id),
            )
        )
        async with self.sessions() as session:
            row = (await session.execute(query)).scalar_one_or_none()
            return _info(row) if row else None

    async def end_session(self, token: str | None) -> None:
        if not token:
            return
        async with self.sessions() as session, session.begin():
            await session.execute(delete(PlayerSession).where(PlayerSession.token_hash == _token_hash(token)))

    async def delete_account(self, player_id: str) -> None:
        """Remove the player; their sessions, passkeys and authenticator go with them (the foreign keys cascade)."""
        async with self.sessions() as session, session.begin():
            await session.execute(delete(Player).where(Player.player_id == uuid.UUID(player_id)))

    # --- the host role -----------------------------------------------------------------------------------------

    async def is_host(self, player_id: str) -> bool:
        async with self.sessions() as session:
            player = await session.get(Player, uuid.UUID(player_id))
            return player is not None and player.is_host

    async def hosts(self) -> list[PlayerInfo]:
        """Every host, by name."""
        async with self.sessions() as session:
            rows = (await session.execute(select(Player).where(Player.is_host).order_by(Player.name_key))).scalars()
            return [_info(player) for player in rows]

    @staticmethod
    async def _eligible(session: AsyncSession, name: str) -> Player:
        """The named player (ignoring case), who may take a role: they have a second factor."""
        found = await session.execute(select(Player).where(Player.name_key == name_key(name)))
        player = found.scalar_one_or_none()
        if player is None:
            raise UnknownPlayerError(name)
        if not await session.scalar(select(_has_second_factor(player.player_id))):
            raise SecondFactorNeededError(player.name)
        return player

    async def make_host(self, name: str) -> PlayerInfo:
        """Make the named player (ignoring case) a host. They need an authenticator app or a passkey first."""
        async with self.sessions() as session, session.begin():
            player = await self._eligible(session, name)
            if not player.approved:
                raise NotApprovedError(player.name)
            player.is_host = True
            return _info(player)

    async def revoke_host(self, player_id: str) -> PlayerInfo | None:
        """End the player's host role: the player, or None when they were not a host. AdminIsHostError for an admin."""
        async with self.sessions() as session, session.begin():
            found = await session.get(Player, uuid.UUID(player_id))
            if found is not None and found.is_admin:
                raise AdminIsHostError(found.name)
            done = await session.execute(
                update(Player)
                .where(Player.player_id == uuid.UUID(player_id), Player.is_host)
                .values(is_host=False)
                .returning(Player)
            )
            player = done.scalar_one_or_none()
            return _info(player) if player else None

    # --- the administrator role, above hosts ---------------------------------------------------------------------

    async def is_admin(self, player_id: str) -> bool:
        async with self.sessions() as session:
            player = await session.get(Player, uuid.UUID(player_id))
            return player is not None and player.is_admin

    async def admin_for(self, token: str | None) -> PlayerInfo | None:
        """The administrator a session token belongs to, under the same second-factor rule as a host."""
        return await self._holder(token, Player.is_admin)

    async def promote_admin(self, name: str) -> PlayerInfo:
        """Make the named player an administrator, and so a host. They need a second factor first, as a host does."""
        async with self.sessions() as session, session.begin():
            player = await self._eligible(session, name)
            player.approved = True  # whoever runs the server has vouched for them
            player.is_admin = True
            player.is_host = True
            return _info(player)

    async def demote_admin(self, name: str) -> PlayerInfo | None:
        """End the administrator role (they stay a host): the player, or None when they were not an administrator."""
        async with self.sessions() as session, session.begin():
            done = await session.execute(
                update(Player)
                .where(Player.name_key == name_key(name), Player.is_admin)
                .values(is_admin=False)
                .returning(Player)
            )
            player = done.scalar_one_or_none()
            return _info(player) if player else None

    # --- approval -------------------------------------------------------------------------------------------------

    async def approve(self, player_id: str) -> PlayerInfo | None:
        """Let a waiting account in: the player, or None when there was nothing to approve."""
        async with self.sessions() as session, session.begin():
            done = await session.execute(
                update(Player)
                .where(Player.player_id == uuid.UUID(player_id), ~Player.approved)
                .values(approved=True)
                .returning(Player)
            )
            player = done.scalar_one_or_none()
            return _info(player) if player else None

    # --- passwords after sign-up -----------------------------------------------------------------------------------

    async def set_password(self, player_id: str, password: str, *, keep_session: str | None) -> None:
        """The player's own new password: ends every session but ``keep_session``. RuleBrokenError if too short."""
        _require_long_enough(password)
        await self._replace_password(player_id, password, keep_session=keep_session, must_change=False)

    async def reset_password(self, player_id: str) -> str:
        """A random password to hand to the player, who must choose another once signed in; every session ends."""
        temporary = secrets.token_urlsafe(12)
        await self._replace_password(player_id, temporary, keep_session=None, must_change=True)
        return temporary

    async def _replace_password(self, player_id: str, password: str, *, keep_session: str | None, must_change: bool) -> None:
        owner = uuid.UUID(player_id)
        secret = _hasher.hash(password)
        async with self.sessions() as session, session.begin():
            await session.execute(
                update(Credential).where(Credential.player_id == owner, Credential.kind == "password").values(secret=secret)
            )
            await session.execute(update(Player).where(Player.player_id == owner).values(must_change_password=must_change))
            others = delete(PlayerSession).where(PlayerSession.player_id == owner)
            if keep_session:
                others = others.where(PlayerSession.token_hash != _token_hash(keep_session))
            await session.execute(others)

    # --- what the Admin page does ----------------------------------------------------------------------------------

    async def accounts_list(self) -> list[Account]:
        """Every account, by name."""
        query = select(Player, _has_second_factor(Player.player_id)).order_by(Player.name_key)
        async with self.sessions() as session:
            return [
                Account(
                    player_id=str(p.player_id),
                    name=p.name,
                    role="admin" if p.is_admin else "host" if p.is_host else "player",
                    status="disabled" if p.disabled else "active" if p.approved else "pending",
                    second_factor=second_factor,
                    last_sign_in=p.last_sign_in_at,
                )
                for p, second_factor in (await session.execute(query)).all()
            ]

    async def find(self, player_id: str) -> PlayerInfo | None:
        async with self.sessions() as session:
            player = await session.get(Player, uuid.UUID(player_id))
            return _info(player) if player else None

    @staticmethod
    async def _spare_the_last_admin(session: AsyncSession, player_id: str) -> None:
        """LastAdminError when the player is the only administrator who can sign in.

        The rows are locked, so two administrators shutting each other out at once cannot both succeed.
        """
        query = select(Player.player_id).where(Player.is_admin, ~Player.disabled).with_for_update()
        if list((await session.execute(query)).scalars()) == [uuid.UUID(player_id)]:
            raise LastAdminError(player_id)

    async def spare_the_last_admin(self, player_id: str) -> None:
        """LastAdminError when removing the player would leave no administrator."""
        async with self.sessions() as session, session.begin():
            await self._spare_the_last_admin(session, player_id)

    async def remove_admin(self, player_id: str) -> bool:
        """End the player's administrator role (they stay a host): False when they were not one."""
        async with self.sessions() as session, session.begin():
            await self._spare_the_last_admin(session, player_id)
            done = await session.execute(
                update(Player)
                .where(Player.player_id == uuid.UUID(player_id), Player.is_admin)
                .values(is_admin=False)
                .returning(Player.player_id)
            )
            return done.scalar_one_or_none() is not None

    async def remove_second_factor(self, player_id: str) -> None:
        """Take away the authenticator app and every passkey (a lost phone), and sign the player out."""
        owner = uuid.UUID(player_id)
        async with self.sessions() as session, session.begin():
            await self._spare_the_last_admin(session, player_id)
            kinds = (*SECOND_FACTORS, "totp-pending")
            await session.execute(delete(Credential).where(Credential.player_id == owner, Credential.kind.in_(kinds)))
            await session.execute(delete(PlayerSession).where(PlayerSession.player_id == owner))

    async def set_disabled(self, player_id: str, *, disabled: bool) -> None:
        """Shut the account out (ending its sessions) or let it back in. LastAdminError for the only administrator."""
        async with self.sessions() as session, session.begin():
            if disabled:
                await self._spare_the_last_admin(session, player_id)
                await session.execute(delete(PlayerSession).where(PlayerSession.player_id == uuid.UUID(player_id)))
            await session.execute(update(Player).where(Player.player_id == uuid.UUID(player_id)).values(disabled=disabled))

    # --- authenticator app (TOTP) -----------------------------------------------------------------------------
    # The secret is kept as JSON {"secret", "last_step"} in a credential of kind "totp-pending" until the player
    # proves their app works with one code, then "totp". last_step stops a code being used twice.

    async def _totp(self, session: AsyncSession, player_id: str, kind: str) -> Credential | None:
        query = select(Credential).where(Credential.player_id == uuid.UUID(player_id), Credential.kind == kind)
        return (await session.execute(query)).scalar_one_or_none()

    async def totp_state(self, player_id: str) -> str:
        """ "on", "pending" (set up but not confirmed) or "off"."""
        async with self.sessions() as session:
            if await self._totp(session, player_id, "totp"):
                return "on"
            return "pending" if await self._totp(session, player_id, "totp-pending") else "off"

    async def start_totp(self, player_id: str, name: str) -> tuple[str, str]:
        """A new secret for the player's app (replacing any unconfirmed one): (secret, otpauth URI)."""
        secret = pyotp.random_base32()
        async with self.sessions() as session, session.begin():
            old = await self._totp(session, player_id, "totp-pending")
            if old:
                await session.delete(old)
            session.add(
                Credential(
                    credential_id=uuid.uuid4(),
                    player_id=uuid.UUID(player_id),
                    kind="totp-pending",
                    secret=json.dumps({"secret": secret, "last_step": None}),
                )
            )
        return secret, pyotp.TOTP(secret).provisioning_uri(name=name, issuer_name=TOTP_ISSUER)

    @staticmethod
    def _matching_step(data: dict[str, Any], code: str, now: float) -> int | None:
        """The time step the code belongs to (this one or a neighbour, for clock drift), unless already used."""
        code = "".join(str(code).split())
        if not code.isdigit():
            return None
        totp = pyotp.TOTP(data["secret"])
        current = int(now // TOTP_STEP)
        for step in (current, current - 1, current + 1):
            if totp.at(step * TOTP_STEP) == code and (data.get("last_step") is None or step > data["last_step"]):
                return step
        return None

    async def confirm_totp(self, player_id: str, code: str) -> bool:
        """Switch the app on once it produced a right code."""
        async with self.sessions() as session, session.begin():
            pending = await self._totp(session, player_id, "totp-pending")
            if pending is None:
                return False
            data = json.loads(pending.secret)
            step = self._matching_step(data, code, self.clock())
            if step is None:
                return False
            old = await self._totp(session, player_id, "totp")
            if old:
                await session.delete(old)
            pending.kind = "totp"
            pending.secret = json.dumps({**data, "last_step": step})
        return True

    async def check_totp(self, player_id: str, code: str | None) -> bool:
        """True when the player's app is on and ``code`` is right and not used before."""
        async with self.sessions() as session, session.begin():
            credential = await self._totp(session, player_id, "totp")
            if credential is None or not code:
                return False
            data = json.loads(credential.secret)
            step = self._matching_step(data, code, self.clock())
            if step is None:
                return False
            credential.secret = json.dumps({**data, "last_step": step})
        return True

    async def remove_totp(self, player_id: str, code: str) -> bool:
        """Switch the app off; it takes a right code, so a borrowed signed-in screen cannot do it."""
        if not await self.check_totp(player_id, code):
            return False
        async with self.sessions() as session, session.begin():
            for kind in ("totp", "totp-pending"):
                credential = await self._totp(session, player_id, kind)
                if credential:
                    await session.delete(credential)
        return True

    # --- passkeys (WebAuthn) ------------------------------------------------------------------------------------
    # A credential of kind "passkey" keeps JSON {"id", "public_key", "sign_count"} (base64url). The browser and the
    # device do the checking; the server verifies their signed answer with py_webauthn (see players_routes.py).

    async def add_passkey(self, player_id: str, credential_id: str, public_key: str, sign_count: int) -> str:
        row_id = uuid.uuid4()
        data = {"id": credential_id, "public_key": public_key, "sign_count": sign_count}
        async with self.sessions() as session, session.begin():
            session.add(
                Credential(credential_id=row_id, player_id=uuid.UUID(player_id), kind="passkey", secret=json.dumps(data))
            )
        return str(row_id)

    async def passkeys(self, player_id: str) -> list[dict[str, Any]]:
        """The player's passkeys: [{"id": row id, "credential_id", "created_at"}]."""
        query = select(Credential).where(Credential.player_id == uuid.UUID(player_id), Credential.kind == "passkey")
        async with self.sessions() as session:
            rows = (await session.execute(query.order_by(Credential.created_at))).scalars()
            return [
                {
                    "id": str(r.credential_id),
                    "credential_id": json.loads(r.secret)["id"],
                    "created_at": r.created_at.isoformat(),
                }
                for r in rows
            ]

    async def find_passkey(self, credential_id: str) -> tuple[PlayerInfo, dict[str, Any]] | None:
        """The player a passkey belongs to and its stored data, by the id the device sends."""
        query = (
            select(Player, Credential)
            .join(Credential, Credential.player_id == Player.player_id)
            .where(Credential.kind == "passkey", Credential.secret.contains(json.dumps(credential_id), autoescape=True))
        )
        async with self.sessions() as session:
            for player, credential in (await session.execute(query)).all():
                data = json.loads(credential.secret)
                if data["id"] == credential_id:
                    return _info(player), {**data, "row": str(credential.credential_id)}
        return None

    async def update_sign_count(self, row_id: str, sign_count: int) -> None:
        async with self.sessions() as session, session.begin():
            credential = await session.get(Credential, uuid.UUID(row_id))
            if credential is not None:
                credential.secret = json.dumps({**json.loads(credential.secret), "sign_count": sign_count})

    async def remove_passkey(self, player_id: str, row_id: str) -> bool:
        async with self.sessions() as session, session.begin():
            credential = await session.get(Credential, uuid.UUID(row_id))
            if credential is None or credential.kind != "passkey" or str(credential.player_id) != player_id:
                return False
            await session.delete(credential)
        return True

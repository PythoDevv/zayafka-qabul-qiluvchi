from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import BigInteger, Boolean, Date, DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, utcnow


class User(Base):
    """A bot user. The primary key IS the Telegram user id."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    first_name: Mapped[str] = mapped_column(String(128), default="")
    last_name: Mapped[str | None] = mapped_column(String(128))
    username: Mapped[str | None] = mapped_column(String(64))
    photo_url: Mapped[str | None] = mapped_column(String(512))
    lang: Mapped[str] = mapped_column(String(2), default="uz")
    # How many join requests the bot may still approve for this user's channels.
    limit_balance: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    approved_total: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    referred_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="SET NULL"))
    referral_paid: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    is_blocked: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    bot_blocked: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # "admin" = bot staff added by a super admin. Super admins come from ADMIN_IDS (.env).
    role: Mapped[str] = mapped_column(String(8), default="user", server_default="user")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    __table_args__ = (Index("ix_users_referred_by", "referred_by"),)


class LimitTx(Base):
    """Ledger of limit changes. Approvals are written as one row per batch."""

    __tablename__ = "limit_txs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"))
    delta: Mapped[int] = mapped_column(BigInteger)
    reason: Mapped[str] = mapped_column(String(16))  # start_bonus | referral | admin | approve
    channel_id: Mapped[int | None] = mapped_column(BigInteger)
    ref_user_id: Mapped[int | None] = mapped_column(BigInteger)
    note: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    __table_args__ = (
        Index("ix_limit_txs_user", "user_id", "created_at"),
        # A referral is paid at most once per invited user.
        Index(
            "uq_limit_txs_referral",
            "ref_user_id",
            unique=True,
            postgresql_where=text("reason = 'referral'"),
        ),
    )


class Channel(Base):
    """A channel/supergroup where the bot is admin. PK = Bot API chat id (-100…)."""

    __tablename__ = "channels"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    owner_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(String(255), default="")
    username: Mapped[str | None] = mapped_column(String(64))
    chat_type: Mapped[str] = mapped_column(String(16), default="channel")
    bot_is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    bot_can_invite: Mapped[bool] = mapped_column(Boolean, default=False)
    helper_is_admin: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # ON → every pending request (old and new) is approved while limit lasts.
    auto_approve: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Manual order: approve this many more pending requests.
    approve_budget: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    approved_count: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    scan_requested: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    last_scan_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    scan_error: Mapped[str | None] = mapped_column(String(255))
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    __table_args__ = (Index("ix_channels_owner", "owner_id"),)


class JoinRequest(Base):
    __tablename__ = "join_requests"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    channel_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("channels.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(BigInteger)
    first_name: Mapped[str | None] = mapped_column(String(128))
    username: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(10), default="pending")  # pending|approved|gone|failed
    source: Mapped[str] = mapped_column(String(8), default="update")  # update | scan
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("uq_join_requests_channel_user", "channel_id", "user_id", unique=True),
        Index("ix_join_requests_queue", "channel_id", "status", "requested_at"),
        Index("ix_join_requests_processed", "status", "processed_at"),
    )


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB)


class Broadcast(Base):
    """Either an HTML text (webapp) or a copy of a post the admin sent to the bot."""

    __tablename__ = "broadcasts"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    text: Mapped[str] = mapped_column(Text, default="", server_default="")
    from_chat_id: Mapped[int | None] = mapped_column(BigInteger)  # copyMessage source
    message_id: Mapped[int | None] = mapped_column(BigInteger)
    buttons: Mapped[Any] = mapped_column(JSONB, nullable=True)  # [[{"text", "url"}, …], …] or null
    status_chat_id: Mapped[int | None] = mapped_column(BigInteger)  # live progress message
    status_msg_id: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(10), default="pending")  # pending|running|done|stopped
    total: Mapped[int] = mapped_column(Integer, default=0)
    sent: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    last_user_id: Mapped[int] = mapped_column(BigInteger, default=0)  # resume cursor
    created_by: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ChannelMember(Base):
    """Helper admins of a channel: manager (controls approving) or viewer (read-only)."""

    __tablename__ = "channel_members"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    channel_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("channels.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(8))  # manager | viewer
    added_by: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    __table_args__ = (
        Index("uq_channel_members", "channel_id", "user_id", unique=True),
        Index("ix_channel_members_user", "user_id"),
    )


class ChannelEvent(Base):
    """Activity log of a channel. Bot approvals are merged into one row per ~10 minutes."""

    __tablename__ = "channel_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    channel_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("channels.id", ondelete="CASCADE"))
    actor_id: Mapped[int | None] = mapped_column(BigInteger)  # null = the bot itself
    kind: Mapped[str] = mapped_column(String(16))
    count: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    note: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    __table_args__ = (Index("ix_channel_events_channel", "channel_id", "id"),)


class ChannelStat(Base):
    """Daily member-count snapshot (worker, hourly upsert of today's row)."""

    __tablename__ = "channel_stats"

    channel_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("channels.id", ondelete="CASCADE"),
                                            primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    members: Mapped[int] = mapped_column(Integer)

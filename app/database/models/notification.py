from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.enums import NotificationType, WaitlistStatus
from app.database.db import AssociationBase, Base
from app.database.models._types import notification_type, waitlist_status


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        Index("ix_notifications_user_unread", "user_id", "is_read", "created_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE")
    )
    reservation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("reservations.id", ondelete="SET NULL")
    )
    type: Mapped[NotificationType] = mapped_column(notification_type)
    message: Mapped[str] = mapped_column(Text)
    is_read: Mapped[bool] = mapped_column(default=False, server_default="false")


class NotificationPreference(AssociationBase):
    """Which channels a user wants for each notification type (Profile screen)."""

    __tablename__ = "notification_preferences"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    type: Mapped[NotificationType] = mapped_column(notification_type, primary_key=True)
    in_app: Mapped[bool] = mapped_column(default=True, server_default="true")
    email: Mapped[bool] = mapped_column(default=True, server_default="true")


class Penalty(Base):
    """Late cancellation (< 24 h before start) blocks new bookings for a week."""

    __tablename__ = "penalties"
    __table_args__ = (
        CheckConstraint("valid_until >= valid_from", name="date_order"),
        Index("ix_penalties_user_valid_until", "user_id", "valid_until"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE")
    )
    reservation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("reservations.id", ondelete="SET NULL")
    )
    reason: Mapped[str] = mapped_column(String(255))
    valid_from: Mapped[date] = mapped_column(Date)
    valid_until: Mapped[date] = mapped_column(Date)


class WaitlistEntry(Base):
    __tablename__ = "waitlist_entries"
    __table_args__ = (
        CheckConstraint("end_at > start_at", name="time_order"),
        UniqueConstraint(
            "laboratory_id",
            "user_id",
            "start_at",
            "end_at",
            name="uq_waitlist_entries_slot_user",
        ),
    )

    laboratory_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("laboratories.id", ondelete="CASCADE")
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[WaitlistStatus] = mapped_column(
        waitlist_status,
        default=WaitlistStatus.WAITING,
        server_default=WaitlistStatus.WAITING.value,
    )

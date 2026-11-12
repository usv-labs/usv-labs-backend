from __future__ import annotations

import uuid
from datetime import date, datetime, time

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    Text,
    Time,
    text,
)
from sqlalchemy.dialects.postgresql import UUID, ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.enums import ReservationStatus
from app.database.db import Base
from app.database.models._types import reservation_status

# 30-minute slots: every boundary is at :00 or :30, with no seconds.
_HALF_HOUR = "EXTRACT(MINUTE FROM {col}) IN (0, 30) AND EXTRACT(SECOND FROM {col}) = 0"


class RecurringSeries(Base):
    """A professor's weekly booking; each occurrence is a row in `reservations`."""

    __tablename__ = "recurring_series"
    __table_args__ = (
        CheckConstraint("day_of_week BETWEEN 1 AND 7", name="iso_day_of_week"),
        CheckConstraint("end_time > start_time", name="time_order"),
        CheckConstraint("end_date >= start_date", name="date_order"),
        CheckConstraint(
            _HALF_HOUR.format(col="start_time")
            + " AND "
            + _HALF_HOUR.format(col="end_time"),
            name="half_hour",
        ),
    )

    laboratory_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("laboratories.id"), index=True
    )
    professor_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), index=True
    )
    day_of_week: Mapped[int] = mapped_column(SmallInteger)  # 1 = Monday (ISO)
    start_time: Mapped[time] = mapped_column(Time)
    end_time: Mapped[time] = mapped_column(Time)
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)


class Reservation(Base):
    """A professor's direct booking or a student's request (PENDING until reviewed)."""

    __tablename__ = "reservations"
    __table_args__ = (
        CheckConstraint("end_at > start_at", name="time_order"),
        CheckConstraint("participants >= 1", name="participants_positive"),
        CheckConstraint(_HALF_HOUR.format(col="start_at"), name="start_half_hour"),
        CheckConstraint(_HALF_HOUR.format(col="end_at"), name="end_half_hour"),
        CheckConstraint(
            "status <> 'REJECTED' OR rejection_reason IS NOT NULL",
            name="rejected_has_reason",
        ),
        CheckConstraint(
            "status <> 'CANCELLED' OR cancelled_at IS NOT NULL",
            name="cancelled_has_timestamp",
        ),
        # Two APPROVED reservations of the same lab can never overlap.
        ExcludeConstraint(
            ("laboratory_id", "="),
            (text("tstzrange(start_at, end_at)"), "&&"),
            name="reservations_no_overlap",
            using="gist",
            where=text("status = 'APPROVED'"),
        ),
        Index("ix_reservations_laboratory_start", "laboratory_id", "start_at"),
        Index(
            "ix_reservations_pending_start",
            "start_at",
            postgresql_where=text("status = 'PENDING'"),
        ),
    )
    # Enforced in the service layer (depend on role / other tables): students need
    # >= 2 participants, the slot must fit the lab's hours, no active penalty.

    laboratory_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("laboratories.id")
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), index=True
    )
    series_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("recurring_series.id", ondelete="SET NULL")
    )
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    participants: Mapped[int] = mapped_column(SmallInteger)
    purpose: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[ReservationStatus] = mapped_column(
        reservation_status,
        default=ReservationStatus.PENDING,
        server_default=ReservationStatus.PENDING.value,
    )
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

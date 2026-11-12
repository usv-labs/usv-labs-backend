from __future__ import annotations

import uuid
from datetime import time

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    SmallInteger,
    String,
    Text,
    Time,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.db import AssociationBase, Base


class Laboratory(Base):
    __tablename__ = "laboratories"
    __table_args__ = (
        CheckConstraint("capacity > 0", name="capacity_positive"),
        CheckConstraint("close_time > open_time", name="hours_order"),
        CheckConstraint(
            "EXTRACT(MINUTE FROM open_time) IN (0, 30)"
            " AND EXTRACT(MINUTE FROM close_time) IN (0, 30)",
            name="hours_half_hour",
        ),
    )

    code: Mapped[str] = mapped_column(String(20), unique=True)
    name: Mapped[str] = mapped_column(String(150))
    building: Mapped[str] = mapped_column(String(50))
    room: Mapped[str] = mapped_column(String(20))
    capacity: Mapped[int] = mapped_column(SmallInteger)
    description: Mapped[str | None] = mapped_column(Text)
    model_3d_url: Mapped[str | None] = mapped_column(Text)
    open_time: Mapped[time] = mapped_column(Time, server_default="08:00")
    close_time: Mapped[time] = mapped_column(Time, server_default="22:00")
    is_active: Mapped[bool] = mapped_column(default=True, server_default="true")


class Equipment(Base):
    __tablename__ = "equipment"

    name: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str | None] = mapped_column(Text)


class LaboratoryEquipment(AssociationBase):
    """How many units of a piece of equipment a laboratory has (informative only)."""

    __tablename__ = "laboratory_equipment"
    __table_args__ = (CheckConstraint("quantity > 0", name="quantity_positive"),)

    laboratory_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("laboratories.id", ondelete="CASCADE"),
        primary_key=True,
    )
    equipment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("equipment.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    quantity: Mapped[int] = mapped_column(SmallInteger)


class LaboratoryPhoto(Base):
    __tablename__ = "laboratory_photos"

    laboratory_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("laboratories.id", ondelete="CASCADE"),
        index=True,
    )
    url: Mapped[str] = mapped_column(Text)
    caption: Mapped[str | None] = mapped_column(String(200))
    sort_order: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0")

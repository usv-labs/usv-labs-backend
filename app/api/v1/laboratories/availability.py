"""Availability calendar: split a laboratory's opening hours into 30-minute slots.

Pure functions only (no database), so the slot rules can be unit tested directly.
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo

from app.core.enums import ReservationStatus, SlotState

from .schemas import TimeSlotResponse

SLOT_LENGTH = timedelta(minutes=30)
MAX_RANGE_DAYS = 31  # from..to inclusive

# Statuses that hold the lab: approved bookings, and past ones already used
_OCCUPYING = {ReservationStatus.APPROVED, ReservationStatus.COMPLETED}


@dataclass(frozen=True)
class Booking:
    """The reservation fields the calendar needs."""

    id: uuid.UUID
    start_at: datetime
    end_at: datetime
    status: ReservationStatus


def day_bounds(date_from: date, date_to: date, tz: tzinfo) -> tuple[datetime, datetime]:
    """[start of `date_from`, start of the day after `date_to`) in local time."""
    return (
        datetime.combine(date_from, time.min, tz),
        datetime.combine(date_to + timedelta(days=1), time.min, tz),
    )


def build_slots(
    date_from: date,
    date_to: date,
    open_time: time,
    close_time: time,
    tz: tzinfo,
    bookings: Iterable[Booking],
) -> list[TimeSlotResponse]:
    """Every 30-minute slot between `open_time` and `close_time`, each day.

    A slot is OCCUPIED if an approved (or completed) booking overlaps it, PENDING
    if only unreviewed requests overlap it, FREE otherwise. Rejected, cancelled
    and expired bookings never block a slot.
    """
    occupying = [b for b in bookings if b.status in _OCCUPYING]
    pending = [b for b in bookings if b.status == ReservationStatus.PENDING]

    slots: list[TimeSlotResponse] = []
    day = date_from
    while day <= date_to:
        # Step in local wall-clock time and attach the zone to each boundary, so
        # the UTC offset is right on both sides of a daylight-saving change.
        wall = datetime.combine(day, open_time)
        close = datetime.combine(day, close_time)
        while wall < close:
            start = wall.replace(tzinfo=tz)
            end = (wall + SLOT_LENGTH).replace(tzinfo=tz)
            slots.append(_slot(start, end, occupying, pending))
            wall += SLOT_LENGTH
        day += timedelta(days=1)
    return slots


def _slot(
    start: datetime, end: datetime, occupying: list[Booking], pending: list[Booking]
) -> TimeSlotResponse:
    for booking in occupying:
        if _overlaps(booking, start, end):
            return TimeSlotResponse(
                start_at=start,
                end_at=end,
                state=SlotState.OCCUPIED,
                reservation_id=booking.id,
            )
    state = (
        SlotState.PENDING
        if any(_overlaps(b, start, end) for b in pending)
        else SlotState.FREE
    )
    return TimeSlotResponse(start_at=start, end_at=end, state=state)


def _overlaps(booking: Booking, start: datetime, end: datetime) -> bool:
    # half-open intervals: a booking ending at 10:00 does not touch the 10:00 slot
    return booking.start_at < end and booking.end_at > start
